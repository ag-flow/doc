"""Règle prudente des vues de liste (mise à jour groupée des templates).

L'opération groupée ne pose aucune question et ne touche à aucune vue que
l'utilisateur a modifiée ou supprimée : vue modifiée dans le bloc → gardée ; vue
supprimée → pas remise. Une vue que seul le template a changé (intacte dans le
bloc) suit le template : la garder figerait les vues à leur premier dépôt. La règle
s'applique DANS la transaction de l'import (pas d'analyse puis d'import en deux
temps). Sans elle — défaut `standard` — rien ne change.
"""

from __future__ import annotations

import pathlib
import uuid
from collections.abc import AsyncIterator

import asyncpg
import pytest

from docflow.templates import bulk_update
from docflow.templates.bulk_update_schemas import TemplateUpdateRef, UntouchedView
from docflow.templates.importer import run_import
from docflow.templates.list_view_plan import PlanItem, resolve_decisions
from tests.bulk_update_helpers import insert_user
from tests.list_view_helpers import (
    WS,
    edit_view,
    install_then_delete,
    plan_of,
    trace,
    variant,
    views_in,
)


def _questions() -> list[PlanItem]:
    return [
        PlanItem(block="epics", view="backlog", plan="ask_overwrite", locally_modified=True),
        PlanItem(block="epics", view="bugs", plan="ask_restore"),
        PlanItem(block="docs", view="documentation", plan="deposit"),
        PlanItem(block="docs", view="guide", plan="ask_overwrite", locally_modified=False),
    ]


def test_prudent_ne_touche_ni_vue_modifiee_ni_vue_supprimee() -> None:
    items = _questions()
    resolve_decisions(items, {}, defaults="prudent")
    assert [(i.decision, i.action) for i in items] == [
        ("keep", "kept"),
        ("skip", "skipped"),
        (None, "deposited"),
        ("overwrite", "overwritten"),  # intacte dans le bloc : suit le template
    ]


def test_standard_reste_le_defaut() -> None:
    items = _questions()
    resolve_decisions(items, {})
    assert [i.action for i in items] == ["kept", "restored", "deposited", "kept"]


def test_une_reponse_donnee_l_emporte_sur_la_regle_prudente() -> None:
    items = _questions()
    resolve_decisions(items, {"epics": {"bugs": "restore"}}, defaults="prudent")
    assert [i.action for i in items] == ["kept", "restored", "deposited", "overwritten"]


async def test_import_prudent_ne_remet_pas_une_vue_supprimee(
    db_pool: asyncpg.Pool, tlv_ws: uuid.UUID, views_lib: pathlib.Path
) -> None:
    await install_then_delete(db_pool, views_lib)
    v3 = variant(views_lib, version=3)
    report = await run_import(
        db_pool, WS, v3.template, views=v3.views, list_view_defaults="prudent"
    )
    assert report.applied
    assert plan_of(report)[("epics", "backlog")] == ("ask_restore", "skipped")
    assert await views_in(db_pool, "epics") == []
    deposit = await trace(db_pool, "epics", "backlog")
    assert deposit is not None and deposit["document_ref"] is None  # la trace reste « supprimée »


async def test_import_prudent_garde_une_vue_modifiee(
    db_pool: asyncpg.Pool, tlv_ws: uuid.UUID, views_lib: pathlib.Path
) -> None:
    await install_then_delete(db_pool, views_lib)
    mine = "name: Mienne\nlevels:\n  - in: [section]\n"
    await edit_view(db_pool, "docs", "documentation", mine)
    changed = "name: Documentation v3\nlevels:\n  - in: [section]\n"
    v3 = variant(views_lib, version=3, extra={"documentation": changed})
    report = await run_import(
        db_pool, WS, v3.template, views=v3.views, list_view_defaults="prudent"
    )
    assert plan_of(report)[("docs", "documentation")] == ("ask_overwrite", "kept")
    assert (await views_in(db_pool, "docs"))[0]["content"] == mine


async def test_import_prudent_fait_suivre_une_vue_intacte_que_le_template_a_changee(
    db_pool: asyncpg.Pool, tlv_ws: uuid.UUID, views_lib: pathlib.Path
) -> None:
    await install_then_delete(db_pool, views_lib)
    changed = "name: Documentation v3\nlevels:\n  - in: [section]\n"
    v3 = variant(views_lib, version=3, extra={"documentation": changed})
    report = await run_import(
        db_pool, WS, v3.template, views=v3.views, list_view_defaults="prudent"
    )
    assert plan_of(report)[("docs", "documentation")] == ("ask_overwrite", "overwritten")
    assert (await views_in(db_pool, "docs"))[0]["content"] == changed


_OWNER = "prudent-owner@test.local"


@pytest.fixture()
async def owner(db_pool: asyncpg.Pool, tlv_ws: uuid.UUID) -> AsyncIterator[uuid.UUID]:
    """Le workspace de test, rendu propriété d'un utilisateur : le périmètre de la
    mise à jour groupée."""
    await db_pool.execute("DELETE FROM app_user WHERE email = $1", _OWNER)
    uid = await insert_user(db_pool, _OWNER)
    await db_pool.execute("UPDATE workspace SET owner_id = $1 WHERE slug = $2", uid, WS)
    yield uid
    await db_pool.execute("DELETE FROM app_user WHERE email = $1", _OWNER)


async def test_regle_prudente_et_vues_laissees_intactes_au_bilan(
    db_pool: asyncpg.Pool, owner: uuid.UUID, views_lib: pathlib.Path
) -> None:
    """Vue supprimée d'un bloc : pas remise, et nommée dans l'aperçu comme au bilan."""
    await install_then_delete(db_pool, views_lib)
    variant(views_lib, version=3)
    expected = [UntouchedView(block="epics", view="backlog", situation="deleted")]

    [seen] = await bulk_update.preview(db_pool, owner, views_lib)
    assert (seen.status, seen.untouched_views) == ("ready", expected)

    refs = [TemplateUpdateRef(workspace=WS, template="vues-demo", from_version=2, to_version=3)]
    [done] = await bulk_update.apply(db_pool, owner, views_lib, refs)
    assert (done.status, done.untouched_views) == ("updated", expected)
    assert await views_in(db_pool, "epics") == []  # pas remise
