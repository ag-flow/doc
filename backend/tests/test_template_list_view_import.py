"""Dépôt des vues de liste d'un template à l'import (ticket T5, lot 1).

Chemin service (`run_import`) : dépôt, idempotence, collisions, refus sans
dépôt partiel, dry_run. Les questions (écraser, remettre) sont dans
`test_template_list_view_decisions.py`. Les blocs « existants » sont
insérés en SQL pour ne pas passer par le dépôt de création de bloc (testé à part).
"""

from __future__ import annotations

import pathlib
import uuid

import asyncpg
import pytest

from docflow.templates.bundle import TemplateViewError
from docflow.templates.importer import run_import
from tests.list_view_helpers import (
    BUGS_VIEW,
    WS,
    add_root_doc,
    edit_view,
    import_bundle,
    install_with_blocks,
    plan_of,
    raw_block,
    trace,
    variant,
    views_in,
)


async def test_installer_depose_les_deux_vues(
    db_pool: asyncpg.Pool, tlv_ws: uuid.UUID, views_lib: pathlib.Path
) -> None:
    await install_with_blocks(db_pool, views_lib)
    report = await import_bundle(db_pool, variant(views_lib, version=2))
    assert plan_of(report) == {
        ("epics", "backlog"): ("deposit", "deposited"),
        ("docs", "documentation"): ("deposit", "deposited"),
    }
    epics = await views_in(db_pool, "epics")
    assert [(v["slug"], v["title"]) for v in epics] == [("backlog", "Backlog")]
    raw = (views_lib / "vues-demo.views" / "backlog.yaml").read_text(encoding="utf-8")
    assert epics[0]["content"] == raw
    docs = await views_in(db_pool, "docs")
    assert [(v["slug"], v["title"]) for v in docs] == [("documentation", "Documentation")]


async def test_rejouer_ne_change_rien_et_ne_demande_rien(
    db_pool: asyncpg.Pool, tlv_ws: uuid.UUID, views_lib: pathlib.Path
) -> None:
    await install_with_blocks(db_pool, views_lib)
    bundle = variant(views_lib, version=2)
    await import_bundle(db_pool, bundle)
    before = await views_in(db_pool, "epics") + await views_in(db_pool, "docs")
    report = await import_bundle(db_pool, bundle)
    assert report.no_op
    assert {p for p, _ in plan_of(report).values()} == {"unchanged"}
    after = await views_in(db_pool, "epics") + await views_in(db_pool, "docs")
    assert after == before  # mêmes documents, même version, même contenu


async def test_nouvelle_version_depose_la_vue_nouvelle_a_cote(
    db_pool: asyncpg.Pool, tlv_ws: uuid.UUID, views_lib: pathlib.Path
) -> None:
    await install_with_blocks(db_pool, views_lib)
    await import_bundle(db_pool, variant(views_lib, version=2, list_views=["backlog"]))
    report = await import_bundle(
        db_pool,
        variant(views_lib, version=3, list_views=["backlog", "bugs"], extra={"bugs": BUGS_VIEW}),
    )
    assert plan_of(report)[("epics", "backlog")] == ("unchanged", "none")
    assert plan_of(report)[("epics", "bugs")] == ("deposit", "deposited")
    assert [v["slug"] for v in await views_in(db_pool, "epics")] == ["backlog", "bugs"]


async def test_plusieurs_blocs_et_collision_inter_blocs_suffixee(
    db_pool: asyncpg.Pool, tlv_ws: uuid.UUID, views_lib: pathlib.Path
) -> None:
    await install_with_blocks(db_pool, views_lib)
    await raw_block(db_pool, "epics-b", "epic")
    await add_root_doc(db_pool, "docs", "documentation")  # slug pris hors vue, ailleurs
    report = await import_bundle(db_pool, variant(views_lib, version=2))
    assert plan_of(report)[("epics-b", "backlog")] == ("deposit", "deposited")
    slugs = {
        blk: [v["slug"] for v in await views_in(db_pool, blk)]
        for blk in ("epics", "epics-b", "docs")
    }
    assert sorted(slugs["epics"] + slugs["epics-b"]) == ["backlog", "backlog-2"]
    assert slugs["docs"] == ["documentation-2"]
    rejoue = await import_bundle(db_pool, variant(views_lib, version=2))
    assert {p for p, _ in plan_of(rejoue).values()} == {"unchanged"}


async def test_template_sans_vue_s_installe_comme_avant(
    db_pool: asyncpg.Pool, tlv_ws: uuid.UUID, template_fixtures_dir: pathlib.Path
) -> None:
    from docflow.templates.bundle import load_bundle

    bundle = load_bundle(template_fixtures_dir / "agile-basic.yaml")
    report = await run_import(db_pool, WS, bundle.template)  # sans `views` : non-régression
    assert report.applied and report.list_view_plan == []
    assert not await db_pool.fetchval(
        "SELECT count(*) FROM workspace_template_list_view WHERE workspace_technical_key = $1",
        tlv_ws,
    )


async def test_vue_invalide_annule_tout_types_compris(
    db_pool: asyncpg.Pool, tlv_ws: uuid.UUID, views_lib: pathlib.Path
) -> None:
    await install_with_blocks(db_pool, views_lib)
    bad = "name: Bugs\nlevels:\n  - in: [bug]\ncolumns:\n  bug: [inexistante]\n"
    bundle = variant(views_lib, version=2, list_views=["backlog", "bugs"], extra={"bugs": bad})
    bundle.template.functional_types.append(
        bundle.template.functional_types[1].model_copy(update={"slug": "nouveau_type"})
    )
    with pytest.raises(TemplateViewError, match=r"vues-demo\.views/bugs\.yaml") as exc:
        await import_bundle(db_pool, bundle)
    assert any("inexistante" in i for i in exc.value.issues)
    assert not await db_pool.fetchval(
        "SELECT count(*) FROM functional_type WHERE slug = 'nouveau_type'"
    )
    assert await views_in(db_pool, "epics") == []
    assert not await db_pool.fetchval("SELECT count(*) FROM template_list_view_deposit")


async def test_vue_citee_non_fournie_refusee_avant_ecriture(
    db_pool: asyncpg.Pool, tlv_ws: uuid.UUID, views_lib: pathlib.Path
) -> None:
    bundle = variant(views_lib, version=1)
    with pytest.raises(TemplateViewError, match="documentation"):
        await run_import(db_pool, WS, bundle.template, views={"backlog": bundle.views["backlog"]})
    assert not await db_pool.fetchval(
        "SELECT count(*) FROM functional_type WHERE workspace_technical_key = $1", tlv_ws
    )


async def test_dry_run_annonce_le_plan_sans_rien_ecrire(
    db_pool: asyncpg.Pool, tlv_ws: uuid.UUID, views_lib: pathlib.Path
) -> None:
    # Workspace vierge : les vues se valident contre les types que le template APPORTE.
    fresh = await import_bundle(db_pool, variant(views_lib, version=1), dry_run=True)
    assert fresh.dry_run and fresh.list_view_plan == []
    await install_with_blocks(db_pool, views_lib)
    await raw_block(db_pool, "epics-b", "epic")
    bundle = variant(views_lib, version=2)
    dry = await import_bundle(db_pool, bundle, dry_run=True)
    assert await views_in(db_pool, "epics") == []
    assert not await db_pool.fetchval("SELECT count(*) FROM template_list_view_deposit")
    assert not await db_pool.fetchval("SELECT count(*) FROM workspace_template_list_view")
    real = await import_bundle(db_pool, bundle)
    as_rows = [(i.block, i.view, i.plan, i.action, i.document_slug) for i in dry.list_view_plan]
    assert as_rows == [
        (i.block, i.view, i.plan, i.action, i.document_slug) for i in real.list_view_plan
    ]
    assert sorted(i.document_slug or "" for i in dry.list_view_plan if i.view == "backlog") == [
        "backlog",
        "backlog-2",
    ]


async def test_vue_retiree_de_list_views_ignoree(
    db_pool: asyncpg.Pool, tlv_ws: uuid.UUID, views_lib: pathlib.Path
) -> None:
    await install_with_blocks(db_pool, views_lib)
    await import_bundle(db_pool, variant(views_lib, version=2))
    edited = await edit_view(db_pool, "epics", "backlog", "name: B2\nlevels:\n  - in: [epic]\n")
    report = await import_bundle(
        db_pool, variant(views_lib, version=3, list_views=["documentation"])
    )
    assert ("epics", "backlog") not in plan_of(report)
    assert (await views_in(db_pool, "epics"))[0]["content"] == edited
    assert await trace(db_pool, "epics", "backlog") is not None
    copie = await db_pool.fetch(
        "SELECT view_slug FROM workspace_template_list_view WHERE workspace_technical_key = $1",
        tlv_ws,
    )
    assert [r["view_slug"] for r in copie] == ["documentation"]  # copie = version importée


async def test_suppression_du_bloc_emporte_la_trace(
    db_pool: asyncpg.Pool, tlv_ws: uuid.UUID, views_lib: pathlib.Path
) -> None:
    await install_with_blocks(db_pool, views_lib)
    await import_bundle(db_pool, variant(views_lib, version=2))
    await db_pool.execute("DELETE FROM data_block WHERE slug = 'epics'")
    assert (
        await db_pool.fetchval(
            "SELECT count(*) FROM template_list_view_deposit WHERE view_slug = 'backlog'"
        )
        == 0
    )


async def test_migration_0087_rejouee_sans_effet(db_pool: asyncpg.Pool) -> None:
    from docflow.db.apply import _MIGRATIONS_DIR, apply

    await apply(db_pool)
    before = [r["version"] for r in await db_pool.fetch("SELECT version FROM schema_migrations")]
    assert "0087_template_list_views" in before
    await apply(db_pool)  # rejoué : rien à appliquer
    after = [r["version"] for r in await db_pool.fetch("SELECT version FROM schema_migrations")]
    assert sorted(after) == sorted(before)
    # Le fichier lui-même est rejouable tel quel (IF NOT EXISTS partout).
    sql = (_MIGRATIONS_DIR / "0087_template_list_views.sql").read_text()
    async with db_pool.acquire() as conn, conn.transaction():
        await conn.execute(sql)
    for table in ("workspace_template_list_view", "template_list_view_deposit"):
        assert await db_pool.fetchval("SELECT to_regclass($1)", table) is not None
