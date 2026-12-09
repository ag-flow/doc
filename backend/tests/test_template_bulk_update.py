"""Mise à jour groupée des templates des workspaces dont l'utilisateur est propriétaire.

Service seul (`templates.bulk_update`) ; surfaces REST et MCP :
`test_template_bulk_update_surfaces.py` ; règle prudente des vues de liste, bout
en bout : `test_template_list_view_prudent.py`. Bibliothèque de test et gestes :
`tests/bulk_update_helpers.py`, écrite dans `tmp_path`.
"""

from __future__ import annotations

import pathlib
from collections.abc import AsyncIterator

import asyncpg
import pytest

from docflow.templates import bulk_update
from docflow.templates.bulk_update_schemas import TemplateUpdateResult
from tests.bulk_update_helpers import Env, insert_user


async def _cleanup(pool: asyncpg.Pool) -> None:
    await pool.execute("DELETE FROM workspace WHERE slug LIKE 'bu-%'")
    await pool.execute("DELETE FROM app_user WHERE email LIKE 'bu-%@test.local'")


@pytest.fixture()
async def env(db_pool: asyncpg.Pool, tmp_path: pathlib.Path) -> AsyncIterator[Env]:
    await _cleanup(db_pool)
    lib = tmp_path / "bu-lib"
    lib.mkdir()
    # Propriétaire admin : être admin ne doit PAS élargir le périmètre.
    me = await insert_user(db_pool, "bu-me@test.local", admin=True)
    other = await insert_user(db_pool, "bu-other@test.local", admin=False)
    yield Env(db_pool, lib, me, other)
    await _cleanup(db_pool)


def _short(results: list[TemplateUpdateResult]) -> list[tuple[str, str, str]]:
    return [(r.workspace, r.template, r.status) for r in results]


# ── Candidats : périmètre et ordre ──────────────────────────────────────────


async def test_candidats_limites_aux_workspaces_dont_on_est_proprietaire(env: Env) -> None:
    await env.workspace("bu-mine", env.me)
    await env.workspace("bu-theirs", env.other)
    await env.workspace("bu-member", env.other)
    await env.pool.execute(
        "INSERT INTO workspace_member (workspace_technical_key, user_id, role)"
        " SELECT workspace_technical_key, $1, 'owner' FROM workspace WHERE slug = 'bu-member'",
        env.me,
    )
    await env.workspace("bu-archived", env.me, archived=True)
    for ws in ("bu-mine", "bu-theirs", "bu-member", "bu-archived"):
        await env.install(ws, "bu-zeta")
    env.publish("bu-zeta", 2)
    assert await env.candidates() == [("bu-mine", "bu-zeta", 1, 2)]


async def test_candidats_dependance_d_abord_et_rien_quand_tout_est_a_jour(env: Env) -> None:
    await env.workspace("bu-dep", env.me)
    await env.install("bu-dep", "bu-zeta")
    await env.install("bu-dep", "bu-alpha")
    env.publish("bu-zeta", 1)
    env.publish("bu-alpha", 1)
    assert await env.candidates() == []  # à jour : rien à proposer
    env.publish("bu-zeta", 2)
    env.publish("bu-alpha", 2)
    assert await env.candidates() == [
        ("bu-dep", "bu-zeta", 1, 2),
        ("bu-dep", "bu-alpha", 1, 2),
    ]


async def test_template_retire_de_la_bibliotheque_n_est_pas_candidat(env: Env) -> None:
    await env.workspace("bu-gone", env.me)
    await env.install("bu-gone", "bu-zeta")
    assert await env.candidates() == []


# ── Aperçu ──────────────────────────────────────────────────────────────────


async def test_apercu_n_ecrit_rien_et_voit_l_enchainement(env: Env) -> None:
    await env.workspace("bu-dep", env.me)
    await env.install("bu-dep", "bu-zeta")
    await env.install("bu-dep", "bu-alpha")
    before = await env.type_count("bu-dep")
    env.publish("bu-zeta", 2)
    env.publish("bu-alpha", 2)

    results = await env.preview()

    assert _short(results) == [("bu-dep", "bu-zeta", "ready"), ("bu-dep", "bu-alpha", "ready")]
    assert results[0].adds > 0 and results[0].workspace_label == "WS bu-dep"
    assert await env.version("bu-dep", "bu-zeta") == 1
    assert await env.version("bu-dep", "bu-alpha") == 1
    assert await env.type_count("bu-dep") == before


async def test_apercu_annonce_un_echec_previsible_avec_sa_raison(env: Env) -> None:
    await env.workspace("bu-clash", env.me)
    await env.install("bu-clash", "bu-clash")
    env.publish("bu-clash", 2)
    [result] = await env.preview()
    assert result.status == "blocked"
    assert result.reason is not None and "conflits bloquants" in result.reason


# ── Exécution ───────────────────────────────────────────────────────────────


async def test_execution_met_a_jour_et_un_echec_n_arrete_pas_les_autres(env: Env) -> None:
    await env.workspace("bu-a", env.me)
    await env.install("bu-a", "bu-clash")
    await env.install("bu-a", "bu-zeta")
    env.publish("bu-clash", 2)
    env.publish("bu-zeta", 2)

    results = await env.apply([("bu-a", "bu-clash", 1, 2), ("bu-a", "bu-zeta", 1, 2)])

    assert _short(results) == [("bu-a", "bu-clash", "failed"), ("bu-a", "bu-zeta", "updated")]
    assert await env.version("bu-a", "bu-clash") == 1  # l'échec n'a rien écrit
    assert await env.version("bu-a", "bu-zeta") == 2


async def test_execution_suit_l_ordre_des_dependances(env: Env) -> None:
    await env.workspace("bu-dep", env.me)
    await env.install("bu-dep", "bu-zeta")
    await env.install("bu-dep", "bu-alpha")
    env.publish("bu-zeta", 2)
    env.publish("bu-alpha", 2)
    # Confirmée dans le désordre : bu-alpha v2 exige ce que bu-zeta v2 apporte.
    results = await env.apply([("bu-dep", "bu-alpha", 1, 2), ("bu-dep", "bu-zeta", 1, 2)])
    assert _short(results) == [("bu-dep", "bu-zeta", "updated"), ("bu-dep", "bu-alpha", "updated")]


async def test_execution_ne_fait_que_la_liste_confirmee_et_rejouee_n_ecrit_rien(env: Env) -> None:
    await env.workspace("bu-a", env.me)
    await env.workspace("bu-b", env.me)
    await env.install("bu-a", "bu-zeta")
    await env.install("bu-b", "bu-zeta")
    env.publish("bu-zeta", 2)

    first = await env.apply([("bu-a", "bu-zeta", 1, 2)])
    assert _short(first) == [("bu-a", "bu-zeta", "updated")]
    assert await env.version("bu-b", "bu-zeta") == 1  # non confirmé : intact

    again = await env.apply([("bu-a", "bu-zeta", 1, 2)])
    assert _short(again) == [("bu-a", "bu-zeta", "skipped")]
    assert again[0].reason == bulk_update.STALE


async def test_execution_ignore_ce_qui_a_change_depuis_l_apercu(env: Env) -> None:
    await env.workspace("bu-a", env.me)
    await env.install("bu-a", "bu-zeta")
    env.publish("bu-zeta", 2)
    # L'aperçu annonçait 1 → 3 ; la bibliothèque porte la v2.
    [result] = await env.apply([("bu-a", "bu-zeta", 1, 3)])
    assert (result.status, result.reason) == ("skipped", bulk_update.STALE)
    assert await env.version("bu-a", "bu-zeta") == 1


async def test_workspace_d_un_autre_ou_inexistant_meme_reponse(env: Env) -> None:
    await env.workspace("bu-theirs", env.other)
    await env.install("bu-theirs", "bu-zeta")
    env.publish("bu-zeta", 2)
    results = await env.apply([("bu-theirs", "bu-zeta", 1, 2), ("bu-nowhere", "bu-zeta", 1, 2)])
    assert [(r.status, r.reason, r.workspace_label) for r in results] == [
        ("skipped", bulk_update.NOT_FOUND, None),
        ("skipped", bulk_update.NOT_FOUND, None),
    ]
    assert await env.version("bu-theirs", "bu-zeta") == 1


async def test_workspace_archive_ignore(env: Env) -> None:
    await env.workspace("bu-old", env.me)
    await env.install("bu-old", "bu-zeta")
    await env.pool.execute("UPDATE workspace SET archived_at = now() WHERE slug = 'bu-old'")
    env.publish("bu-zeta", 2)
    [result] = await env.apply([("bu-old", "bu-zeta", 1, 2)])
    assert (result.status, result.reason) == ("skipped", bulk_update.ARCHIVED)
    assert await env.version("bu-old", "bu-zeta") == 1


async def test_aucun_candidat(env: Env) -> None:
    assert await env.candidates() == []
    assert await env.preview() == []
    assert await env.apply([]) == []
