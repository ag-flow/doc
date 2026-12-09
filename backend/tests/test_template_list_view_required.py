"""Import qui exige une réponse à chaque question de vue (ticket T5, lot 3b).

L'interface pose les questions d'un dry_run, puis importe avec les réponses. Si la
situation change entre les deux (vue supprimée ou modifiée ailleurs, nouveau bloc,
nouvelle version), une question NOUVELLE apparaît : sans `require_list_view_decisions`
le défaut serveur la trancherait (remettre une vue supprimée) sans que l'utilisateur
ait répondu. Avec le drapeau, l'import est refusé (422 / `invalid`), rien n'est écrit,
et le refus porte le plan courant pour reposer les questions. Sans lui, rien ne change.
Surfaces REST et MCP : `test_template_list_view_required_surfaces.py`.
"""

from __future__ import annotations

import pathlib
import uuid

import asyncpg
import pytest

from docflow.templates.importer import run_import
from docflow.templates.list_view_plan import (
    ListViewDecisionError,
    ListViewDecisionsRequiredError,
    PlanItem,
    resolve_decisions,
)
from tests.list_view_helpers import (
    WS,
    delete_doc,
    import_bundle,
    install_then_delete,
    install_with_blocks,
    plan_of,
    raw_block,
    trace,
    variant,
    views_in,
)


def _questions() -> list[PlanItem]:
    return [
        PlanItem(block="epics", view="backlog", plan="ask_overwrite"),
        PlanItem(block="epics", view="bugs", plan="ask_restore"),
        PlanItem(block="docs", view="documentation", plan="deposit"),
    ]


# ── Partie pure : `resolve_decisions` ───────────────────────────────────────


def test_sans_exigence_le_defaut_repond_comme_avant() -> None:
    items = _questions()
    resolve_decisions(items, {})
    assert [(i.decision, i.action) for i in items] == [
        ("keep", "kept"),
        ("restore", "restored"),
        (None, "deposited"),
    ]


def test_exigence_une_question_sans_reponse_refuse_et_rend_le_plan() -> None:
    items = _questions()
    with pytest.raises(ListViewDecisionsRequiredError) as exc:
        resolve_decisions(items, {"epics": {"backlog": "keep"}}, require_explicit=True)
    err = exc.value
    assert isinstance(err, ListViewDecisionError)  # même famille : même traitement
    assert err.summary == "questions de vues sans réponse"
    assert [(i.block, i.view, i.plan) for i in err.unanswered] == [("epics", "bugs", "ask_restore")]
    assert err.issues == [
        "bloc 'epics', vue 'bugs' : ask_restore, réponse attendue (restore ou skip)"
    ]
    assert err.plan == items
    # Refusé : rien n'est décidé, pas même la réponse donnée.
    assert all(i.decision is None and i.action == "none" for i in items)


def test_exigence_reponse_inadaptee_et_question_oubliee_rapportees_d_un_coup() -> None:
    with pytest.raises(ListViewDecisionsRequiredError) as exc:
        resolve_decisions(_questions(), {"epics": {"backlog": "restore"}}, require_explicit=True)
    assert exc.value.summary == "décisions de vues refusées"
    assert len(exc.value.issues) == 2
    assert "'restore' ne s'applique pas à ask_overwrite" in exc.value.issues[0]
    assert [i.view for i in exc.value.unanswered] == ["bugs"]


def test_exigence_toutes_les_reponses_donnees_appliquees() -> None:
    items = _questions()
    resolve_decisions(
        items, {"epics": {"backlog": "overwrite", "bugs": "skip"}}, require_explicit=True
    )
    assert [i.action for i in items] == ["overwritten", "skipped", "deposited"]


# ── Import : la situation change entre le dry_run et l'import ───────────────


async def test_question_nouvelle_apres_le_dry_run_refusee_sans_rien_remettre(
    db_pool: asyncpg.Pool, tlv_ws: uuid.UUID, views_lib: pathlib.Path
) -> None:
    await install_with_blocks(db_pool, views_lib)
    bundle = variant(views_lib, version=2)
    await import_bundle(db_pool, bundle)
    dry = await run_import(
        db_pool,
        WS,
        bundle.template,
        views=bundle.views,
        dry_run=True,
        require_list_view_decisions=True,
    )
    assert {p for p, _ in plan_of(dry).values()} == {"unchanged"}  # aucune question posée
    await delete_doc(db_pool, (await views_in(db_pool, "epics"))[0]["id"])
    with pytest.raises(ListViewDecisionsRequiredError) as exc:
        await run_import(
            db_pool,
            WS,
            bundle.template,
            views=bundle.views,
            list_view_decisions={},
            require_list_view_decisions=True,
        )
    assert [(i.block, i.view, i.plan) for i in exc.value.unanswered] == [
        ("epics", "backlog", "ask_restore")
    ]
    assert {(i.block, i.plan) for i in exc.value.plan} == {
        ("epics", "ask_restore"),
        ("docs", "unchanged"),
    }
    assert await views_in(db_pool, "epics") == []  # la vue supprimée n'est pas remise
    assert (await trace(db_pool, "epics", "backlog"))["document_ref"] is None


async def test_refus_sans_aucune_ecriture_types_compris(
    db_pool: asyncpg.Pool, tlv_ws: uuid.UUID, views_lib: pathlib.Path
) -> None:
    await install_then_delete(db_pool, views_lib)
    await raw_block(db_pool, "epics-2", "epic")  # recevrait un dépôt si l'import passait
    bundle = variant(views_lib, version=3)
    bundle.template.functional_types.append(
        bundle.template.functional_types[1].model_copy(update={"slug": "nouveau_type"})
    )
    with pytest.raises(ListViewDecisionsRequiredError):
        await run_import(
            db_pool, WS, bundle.template, views=bundle.views, require_list_view_decisions=True
        )
    assert not await db_pool.fetchval(
        "SELECT count(*) FROM functional_type WHERE slug = 'nouveau_type'"
    )
    assert await views_in(db_pool, "epics-2") == []
    assert await views_in(db_pool, "epics") == []
    version = await db_pool.fetchval(
        "SELECT version FROM workspace_template_import WHERE template = 'vues-demo'"
        " AND workspace_technical_key = $1",
        tlv_ws,
    )
    assert version == 2


async def test_dry_run_avec_le_drapeau_annonce_les_questions_sans_refuser(
    db_pool: asyncpg.Pool, tlv_ws: uuid.UUID, views_lib: pathlib.Path
) -> None:
    await install_then_delete(db_pool, views_lib)
    bundle = variant(views_lib, version=2)
    dry = await run_import(
        db_pool,
        WS,
        bundle.template,
        views=bundle.views,
        dry_run=True,
        require_list_view_decisions=True,
    )
    assert plan_of(dry)[("epics", "backlog")][0] == "ask_restore"
    assert await views_in(db_pool, "epics") == []


async def test_drapeau_avec_toutes_les_reponses_applique_les_reponses(
    db_pool: asyncpg.Pool, tlv_ws: uuid.UUID, views_lib: pathlib.Path
) -> None:
    await install_then_delete(db_pool, views_lib)
    bundle = variant(views_lib, version=2)
    report = await run_import(
        db_pool,
        WS,
        bundle.template,
        views=bundle.views,
        list_view_decisions={"epics": {"backlog": "skip"}},
        require_list_view_decisions=True,
    )
    assert plan_of(report)[("epics", "backlog")] == ("ask_restore", "skipped")
    assert await views_in(db_pool, "epics") == []


async def test_drapeau_sans_question_importe_comme_avant(
    db_pool: asyncpg.Pool, tlv_ws: uuid.UUID, views_lib: pathlib.Path
) -> None:
    await install_with_blocks(db_pool, views_lib)
    bundle = variant(views_lib, version=2)
    report = await run_import(
        db_pool,
        WS,
        bundle.template,
        views=bundle.views,
        list_view_decisions={},
        require_list_view_decisions=True,
    )
    assert report.applied
    assert set(plan_of(report).values()) == {("deposit", "deposited")}
