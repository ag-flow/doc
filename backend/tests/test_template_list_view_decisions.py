"""Questions de l'import avec vues : écraser une vue modifiée, remettre une vue
supprimée, vue faite main (ticket T5, lot 1).

Défauts API/MCP : garder une vue différente, remettre une vue supprimée ; une
réponse donnée s'applique vue par vue, une réponse inadaptée est refusée.
"""

from __future__ import annotations

import pathlib
import uuid

import asyncpg
import pytest

from docflow.templates.list_view_plan import ListViewDecisionError
from tests.list_view_helpers import (
    BUGS_VIEW,
    delete_doc,
    edit_view,
    import_bundle,
    install_with_blocks,
    manual_view,
    plan_of,
    raw_block,
    trace,
    variant,
    views_in,
)


async def test_vue_modifiee_gardee_par_defaut_et_question_reposee(
    db_pool: asyncpg.Pool, tlv_ws: uuid.UUID, views_lib: pathlib.Path
) -> None:
    await install_with_blocks(db_pool, views_lib)
    bundle = variant(views_lib, version=2)
    await import_bundle(db_pool, bundle)
    edited = await edit_view(
        db_pool, "epics", "backlog", "name: Mon backlog\nlevels:\n  - in: [epic]\n"
    )
    for _ in range(2):  # la question revient tant que les contenus diffèrent
        report = await import_bundle(db_pool, bundle)
        item = next(i for i in report.list_view_plan if i.block == "epics")
        assert (item.view, item.plan, item.action, item.decision) == (
            "backlog",
            "ask_overwrite",
            "kept",
            "keep",
        )
        assert item.locally_modified is True and item.template_changed is False
    assert (await views_in(db_pool, "epics"))[0]["content"] == edited


async def test_vue_modifiee_ecrasee_sur_reponse_oui(
    db_pool: asyncpg.Pool, tlv_ws: uuid.UUID, views_lib: pathlib.Path
) -> None:
    await install_with_blocks(db_pool, views_lib)
    bundle = variant(views_lib, version=2)
    await import_bundle(db_pool, bundle)
    await edit_view(db_pool, "epics", "backlog", "name: Mon backlog\nlevels:\n  - in: [epic]\n")
    report = await import_bundle(db_pool, bundle, {"epics": {"backlog": "overwrite"}})
    assert plan_of(report)[("epics", "backlog")] == ("ask_overwrite", "overwritten")
    view = (await views_in(db_pool, "epics"))[0]
    assert view["content"] == bundle.views["backlog"].content and view["version"] == 3
    assert view["title"] == "Backlog"
    again = await import_bundle(db_pool, bundle)
    assert plan_of(again)[("epics", "backlog")] == ("unchanged", "none")


async def test_vue_supprimee_remise_par_defaut(
    db_pool: asyncpg.Pool, tlv_ws: uuid.UUID, views_lib: pathlib.Path
) -> None:
    await install_with_blocks(db_pool, views_lib)
    bundle = variant(views_lib, version=2)
    await import_bundle(db_pool, bundle)
    await delete_doc(db_pool, (await views_in(db_pool, "epics"))[0]["id"])
    assert (await trace(db_pool, "epics", "backlog"))["document_ref"] is None
    report = await import_bundle(db_pool, bundle)
    assert plan_of(report)[("epics", "backlog")] == ("ask_restore", "restored")
    restored = await views_in(db_pool, "epics")
    assert [v["slug"] for v in restored] == ["backlog"]
    assert (await trace(db_pool, "epics", "backlog"))["document_ref"] == restored[0]["id"]


async def test_vue_supprimee_non_remise_sur_reponse_non(
    db_pool: asyncpg.Pool, tlv_ws: uuid.UUID, views_lib: pathlib.Path
) -> None:
    await install_with_blocks(db_pool, views_lib)
    bundle = variant(views_lib, version=2)
    await import_bundle(db_pool, bundle)
    await delete_doc(db_pool, (await views_in(db_pool, "epics"))[0]["id"])
    report = await import_bundle(db_pool, bundle, {"epics": {"backlog": "skip"}})
    assert plan_of(report)[("epics", "backlog")] == ("ask_restore", "skipped")
    assert await views_in(db_pool, "epics") == []
    again = await import_bundle(db_pool, bundle)  # sans réponse : défaut API = remettre
    assert plan_of(again)[("epics", "backlog")] == ("ask_restore", "restored")


async def test_reponse_donnee_vue_par_vue(
    db_pool: asyncpg.Pool, tlv_ws: uuid.UUID, views_lib: pathlib.Path
) -> None:
    await install_with_blocks(db_pool, views_lib)
    bundle = variant(
        views_lib, version=2, list_views=["backlog", "bugs"], extra={"bugs": BUGS_VIEW}
    )
    await import_bundle(db_pool, bundle)
    await edit_view(db_pool, "epics", "backlog", "name: B2\nlevels:\n  - in: [epic]\n")
    kept = await edit_view(db_pool, "epics", "bugs", "name: Bugs 2\nlevels:\n  - in: [bug]\n")
    report = await import_bundle(
        db_pool, bundle, {"epics": {"backlog": "overwrite", "bugs": "keep"}}
    )
    assert plan_of(report)[("epics", "backlog")] == ("ask_overwrite", "overwritten")
    assert plan_of(report)[("epics", "bugs")] == ("ask_overwrite", "kept")
    contents = {v["slug"]: v["content"] for v in await views_in(db_pool, "epics")}
    assert contents == {"backlog": bundle.views["backlog"].content, "bugs": kept}


@pytest.mark.parametrize(
    "decisions",
    [
        {"epics": {"backlog": "restore"}},  # vue modifiée : overwrite|keep
        {"docs": {"documentation": "keep"}},  # vue inchangée : aucune question
        {"inconnu": {"backlog": "keep"}},  # bloc absent du plan
        {"epics": {"fantome": "keep"}},  # vue absente du plan
    ],
)
async def test_reponse_inadaptee_refusee_sans_rien_ecrire(
    db_pool: asyncpg.Pool,
    tlv_ws: uuid.UUID,
    views_lib: pathlib.Path,
    decisions: dict[str, dict[str, str]],
) -> None:
    await install_with_blocks(db_pool, views_lib)
    await import_bundle(db_pool, variant(views_lib, version=2))
    await edit_view(db_pool, "epics", "backlog", "name: B2\nlevels:\n  - in: [epic]\n")
    await raw_block(db_pool, "epics-2", "epic")  # recevrait un dépôt si l'import passait
    with pytest.raises(ListViewDecisionError) as exc:
        await import_bundle(db_pool, variant(views_lib, version=3), decisions)
    assert exc.value.issues
    assert await views_in(db_pool, "epics-2") == []
    assert (
        await db_pool.fetchval(
            "SELECT version FROM workspace_template_import WHERE template = 'vues-demo'"
            " AND workspace_technical_key = $1",
            tlv_ws,
        )
        == 2
    )


async def test_vue_faite_main_intacte_et_signalee(
    db_pool: asyncpg.Pool, tlv_ws: uuid.UUID, views_lib: pathlib.Path
) -> None:
    await install_with_blocks(db_pool, views_lib)
    homonyme = await manual_view(
        db_pool, "epics", "backlog", "name: À moi\nlevels:\n  - in: [epic]\n"
    )
    autre = await manual_view(db_pool, "epics", "perso", "name: Perso\nlevels:\n  - in: [bug]\n")
    report = await import_bundle(db_pool, variant(views_lib, version=2))
    assert plan_of(report)[("epics", "backlog")] == ("skipped_manual", "none")
    await import_bundle(db_pool, variant(views_lib, version=2), {})
    views = {v["id"]: v for v in await views_in(db_pool, "epics")}
    assert set(views) == {homonyme, autre}
    assert all(v["version"] == 1 for v in views.values())
    assert await trace(db_pool, "epics", "backlog") is None


async def test_remise_reverifie_la_collision_dans_le_bloc(
    db_pool: asyncpg.Pool, tlv_ws: uuid.UUID, views_lib: pathlib.Path
) -> None:
    await install_with_blocks(db_pool, views_lib)
    bundle = variant(views_lib, version=2)
    await import_bundle(db_pool, bundle)
    await delete_doc(db_pool, (await views_in(db_pool, "epics"))[0]["id"])
    manuelle = await manual_view(db_pool, "epics", "backlog", "name: M\nlevels:\n  - in: [epic]\n")
    report = await import_bundle(db_pool, bundle, {})
    assert plan_of(report)[("epics", "backlog")] == ("skipped_manual", "none")
    assert [v["id"] for v in await views_in(db_pool, "epics")] == [manuelle]
