"""Outils partagés des tests de dépôt de vues par un template (ticket T5).

Le workspace `tlv-ws` et la bibliothèque `views_lib` sont des fixtures de
`conftest.py` ; ce module porte les gestes : écrire une version du template,
importer, poser un bloc, éditer ou supprimer une vue comme le ferait l'interface.
"""

from __future__ import annotations

import pathlib
import uuid
from typing import Any

import asyncpg
import yaml

from docflow.documents import service as doc_svc
from docflow.list_views import service as lv_svc
from docflow.schemas.document import DocumentUpdate
from docflow.templates.bundle import TemplateBundle, load_bundle
from docflow.templates.importer import ImportReport, run_import

WS = "tlv-ws"

#: Troisième vue, pour les blocs `epic`, écrite par les tests (absente de la galerie).
BUGS_VIEW = "name: Bugs\nlevels:\n  - in: [bug]\ncolumns:\n  bug: [statut, severite]\n"

#: Vues citées par le template figé.
FIXTURE_VIEWS = ["backlog", "documentation"]


def variant(
    lib: pathlib.Path,
    *,
    version: int,
    list_views: list[str] | None = None,
    extra: dict[str, str] | None = None,
) -> TemplateBundle:
    """Réécrit `vues-demo.yaml` à cette version et le recharge.

    `list_views` : vues citées (défaut : celles du template figé ; `[]` : aucune)."""
    path = lib / "vues-demo.yaml"
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    raw["version"] = version
    cited = FIXTURE_VIEWS if list_views is None else list_views
    if cited:
        raw["list_views"] = cited
    else:
        raw.pop("list_views", None)
    path.write_text(yaml.safe_dump(raw, allow_unicode=True, sort_keys=False), encoding="utf-8")
    for slug, text in (extra or {}).items():
        (lib / "vues-demo.views" / f"{slug}.yaml").write_text(text, encoding="utf-8")
    return load_bundle(path)


async def import_bundle(
    pool: asyncpg.Pool,
    bundle: TemplateBundle,
    decisions: dict[str, dict[str, str]] | None = None,
    *,
    dry_run: bool = False,
) -> ImportReport:
    return await run_import(
        pool,
        WS,
        bundle.template,
        views=bundle.views,
        list_view_decisions=decisions,  # type: ignore[arg-type]
        dry_run=dry_run,
    )


async def install_with_blocks(pool: asyncpg.Pool, lib: pathlib.Path) -> None:
    """Types posés par une version SANS vue, puis un bloc par racine (`epics`, `docs`)."""
    await import_bundle(pool, variant(lib, version=1, list_views=[]))
    await raw_block(pool, "epics", "epic")
    await raw_block(pool, "docs", "section")


async def install_then_delete(pool: asyncpg.Pool, lib: pathlib.Path) -> None:
    """v2 déposée dans `epics` et `docs` ; puis quelqu'un supprime la vue de `epics`."""
    await install_with_blocks(pool, lib)
    await import_bundle(pool, variant(lib, version=2))
    await delete_doc(pool, (await views_in(pool, "epics"))[0]["id"])


def plan_of(report: ImportReport) -> dict[tuple[str, str], tuple[str, str]]:
    return {(i.block, i.view): (i.plan, i.action) for i in report.list_view_plan}


async def _wk(pool: asyncpg.Pool) -> uuid.UUID:
    wk: uuid.UUID = await pool.fetchval(
        "SELECT workspace_technical_key FROM workspace WHERE slug = $1", WS
    )
    return wk


async def _block_id(pool: asyncpg.Pool, block_slug: str) -> uuid.UUID:
    bid: uuid.UUID = await pool.fetchval(
        "SELECT id FROM data_block WHERE workspace_technical_key = $1 AND slug = $2",
        await _wk(pool),
        block_slug,
    )
    return bid


async def raw_block(pool: asyncpg.Pool, slug: str, type_slug: str) -> uuid.UUID:
    """Bloc posé en SQL : un bloc « existant », qui n'a pas reçu le dépôt de création."""
    wk = await _wk(pool)
    bid: uuid.UUID = await pool.fetchval(
        "INSERT INTO data_block (slug, label, functional_type_ref, workspace_technical_key)"
        " SELECT $1, $1, id, $2 FROM functional_type"
        " WHERE workspace_technical_key = $2 AND slug = $3 RETURNING id",
        slug,
        wk,
        type_slug,
    )
    return bid


async def views_in(pool: asyncpg.Pool, block_slug: str) -> list[dict[str, Any]]:
    rows = await pool.fetch(
        "SELECT d.doc_technical_key AS id, d.slug, d.title, d.version, v.content"
        " FROM document d"
        " JOIN document_version v ON v.document_ref = d.doc_technical_key"
        "  AND v.version_number = d.version"
        " WHERE d.data_block_ref = $1 AND d.is_list_view ORDER BY d.slug",
        await _block_id(pool, block_slug),
    )
    return [dict(r) for r in rows]


async def _view_id(pool: asyncpg.Pool, block_slug: str, view_slug: str) -> uuid.UUID:
    return next(v["id"] for v in await views_in(pool, block_slug) if v["slug"] == view_slug)


async def edit_view(pool: asyncpg.Pool, block_slug: str, view_slug: str, content: str) -> str:
    """Modifie la vue par le chemin d'écriture générique (celui de l'interface)."""
    doc_id = await _view_id(pool, block_slug, view_slug)
    version = await pool.fetchval(
        "SELECT version FROM document WHERE doc_technical_key = $1", doc_id
    )
    await doc_svc.update_document(
        pool, WS, doc_id, DocumentUpdate(content=content, expected_version=version)
    )
    return content


async def delete_doc(pool: asyncpg.Pool, doc_id: uuid.UUID) -> None:
    await doc_svc.delete_document(pool, WS, doc_id)


async def manual_view(pool: asyncpg.Pool, block_slug: str, slug: str, content: str) -> uuid.UUID:
    """Vue créée à la main dans le bloc, par la route des vues (T4)."""
    out = await lv_svc.create_block_view(
        pool, WS, block_slug, lv_svc.ListViewCreate(title=slug, slug=slug, content=content), None
    )
    return out.id


async def add_root_doc(pool: asyncpg.Pool, block_slug: str, slug: str) -> uuid.UUID:
    """Document racine ordinaire (pas une vue) portant `slug` dans le workspace."""
    bid = await _block_id(pool, block_slug)
    doc_id: uuid.UUID = await pool.fetchval(
        "INSERT INTO document (title, type, functional_type_ref, workspace_technical_key,"
        " data_block_ref, slug)"
        " SELECT $1, 'markdown', b.functional_type_ref, b.workspace_technical_key, b.id, $1"
        " FROM data_block b WHERE b.id = $2 RETURNING doc_technical_key",
        slug,
        bid,
    )
    return doc_id


async def trace(pool: asyncpg.Pool, block_slug: str, view_slug: str) -> asyncpg.Record | None:
    row: asyncpg.Record | None = await pool.fetchrow(
        "SELECT document_ref, deposited_hash FROM template_list_view_deposit"
        " WHERE data_block_ref = $1 AND view_slug = $2",
        await _block_id(pool, block_slug),
        view_slug,
    )
    return row
