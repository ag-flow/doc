"""Rendu d'une vue de liste : ce qu'elle montre, page par page (épic Vues de liste, T2).

Lit la vue (document `list-view` du bloc), la revalide contre le workspace — un
type ou une propriété supprimé depuis son écriture la rend inutilisable, avec un
message qui dit quoi corriger (422), sans rien casser d'autre — puis calcule :

- les colonnes : l'union des colonnes des types que la vue peut montrer, deux
  colonnes de même SLUG n'en faisant qu'une (décision de Gael) ;
- le niveau 1, trié et paginé par le serveur ;
- les niveaux suivants, complets pour chaque objet de la page, triés à
  l'intérieur de chaque parent : un tri ne sort jamais un enfant de son parent ;
- les filtres de la vue et leurs tags (T3) : un tag actif ne garde, pour le type
  que vise son filtre, que les objets qui ont l'une des valeurs actives.

Aucun type ni propriété n'est connu du code : tout vient de la vue.
"""

from __future__ import annotations

import uuid
from typing import Any

import asyncpg
from fastapi import HTTPException

from docflow.codecs.list_view import ListViewCodec
from docflow.db.helpers import require_workspace
from docflow.documents.block_query import _load_values, _resolve_block
from docflow.documents.list_view_validation import ensure_list_view_valid
from docflow.list_views import render_filters, render_sql
from docflow.list_views.render_filters import ActiveFilter
from docflow.list_views.render_schemas import (
    TITLE_SORT,
    ListViewColumn,
    ListViewItem,
    ListViewRows,
    SortDir,
)
from docflow.list_views.render_sql import Sort

_SELECT_VIEW = """
SELECT d.title, dv.content
FROM document d
JOIN document_version dv
    ON dv.document_ref = d.doc_technical_key AND dv.version_number = d.version
WHERE d.doc_technical_key = $1 AND d.data_block_ref = $2 AND d.is_list_view
"""

_SELECT_DEFS = """
SELECT ft.slug AS type_slug, pd.slug AS prop_slug, pd.label, pd.type
FROM properties_defs pd
JOIN functional_type ft ON ft.id = pd.functional_type_ref
WHERE ft.workspace_technical_key = $1
"""

_CODEC = ListViewCodec()


def _visible_types(levels: list[dict[str, Any]]) -> set[str] | None:
    """Types que la vue peut montrer ; None si un niveau sans `IN` montre tout."""
    if any("in" not in level for level in levels):
        return None
    return {slug for level in levels for slug in level["in"]}


def view_columns(
    view: dict[str, Any], defs: dict[tuple[str, str], tuple[str, str]]
) -> list[ListViewColumn]:
    """Colonnes de la grille, dans l'ordre où la vue les déclare. Une colonne déjà
    vue (même slug) n'est pas répétée ; son libellé et son type de propriété sont
    ceux du premier type qui la déclare (`defs` : (type, propriété) → (libellé, type))."""
    visible = _visible_types(view["levels"])
    columns: dict[str, ListViewColumn] = {}
    for type_slug, props in (view.get("columns") or {}).items():
        if visible is not None and type_slug not in visible:
            continue
        for prop in props or []:
            if prop not in columns:
                label, prop_type = defs.get((type_slug, prop), (prop, "text"))
                columns[prop] = ListViewColumn(slug=prop, label=label, type=prop_type)
    return list(columns.values())


def _check_sort(sort: str, columns: list[ListViewColumn]) -> None:
    allowed = [TITLE_SORT, *(c.slug for c in columns)]
    if sort not in allowed:
        raise HTTPException(
            status_code=422,
            detail=f"tri inconnu : « {sort} » ; colonnes de la vue : {', '.join(allowed)}",
        )


async def load_view(
    conn: asyncpg.Connection, ws_slug: str, block_id: uuid.UUID, view_id: uuid.UUID
) -> dict[str, Any]:
    row = await conn.fetchrow(_SELECT_VIEW, view_id, block_id)
    if row is None:
        raise HTTPException(status_code=404, detail="vue de liste introuvable dans ce bloc")
    # Même contrôle qu'à l'écriture : forme, puis renvois au workspace actuel.
    await ensure_list_view_valid(conn, ws_slug, row["content"])
    return _CODEC.parse(row["content"])


async def _fetch_levels(
    conn: asyncpg.Connection,
    block_id: uuid.UUID,
    levels: list[dict[str, Any]],
    filters: list[ActiveFilter],
    sort: Sort,
    page: int,
    page_size: int,
) -> tuple[int, list[list[asyncpg.Record]]]:
    """(nombre d'objets du niveau 1, lignes de chaque niveau affiché)."""
    first_in = levels[0].get("in")
    roots_only = first_in is None and len(levels) > 1
    sql, args = render_sql.first_level_count(block_id, first_in, roots_only, filters)
    total: int = await conn.fetchval(sql, *args)
    sql, args = render_sql.first_level_page(
        block_id, first_in, roots_only, filters, sort, page, page_size
    )
    rows = await conn.fetch(sql, *args)
    by_level = [list(rows)]
    for level in levels[1:]:
        parents = [r["id"] for r in by_level[-1]]
        if not parents:
            break
        sql, args = render_sql.next_level(block_id, parents, level.get("in"), filters, sort)
        by_level.append(list(await conn.fetch(sql, *args)))
    return total, by_level


def _assemble(
    by_level: list[list[asyncpg.Record]], values: dict[uuid.UUID, Any]
) -> list[ListViewItem]:
    """Imbrique chaque niveau sous ses parents, dans l'ordre rendu par le serveur."""
    items: dict[uuid.UUID, ListViewItem] = {}

    def make(row: asyncpg.Record) -> ListViewItem:
        item = ListViewItem(
            id=row["id"],
            title=row["title"],
            functional_type_slug=row["functional_type_slug"],
            type=row["type"],
            updated_at=row["updated_at"],
            updated_by=row["updated_by"],
            properties=values.get(row["id"], []),
        )
        items[row["id"]] = item
        return item

    roots = [make(r) for r in by_level[0]]
    for rows in by_level[1:]:
        for row in rows:
            items[row["anchor"]].children.append(make(row))
    return roots


async def render_view(
    pool: asyncpg.Pool,
    ws_slug: str,
    block_slug: str,
    view_id: uuid.UUID,
    *,
    page: int,
    page_size: int,
    sort: str,
    direction: SortDir,
    active_filters: list[str] | None = None,
) -> ListViewRows:
    """Une page de la vue `view_id` du bloc. 404 si la vue n'est pas de ce bloc,
    422 si elle ne correspond plus au workspace, si le tri n'est pas une colonne
    ou si un tag actif n'existe pas (`active_filters` : `<rang>:<valeur>,…`)."""
    # Un seul instantané : le total et la page doivent décrire le même état.
    async with pool.acquire() as conn, conn.transaction(isolation="repeatable_read", readonly=True):
        wk = await require_workspace(conn, ws_slug)
        block_id = await _resolve_block(conn, wk, block_slug)
        view = await load_view(conn, ws_slug, block_id, view_id)
        defs = {
            (r["type_slug"], r["prop_slug"]): (r["label"], r["type"])
            for r in await conn.fetch(_SELECT_DEFS, wk)
        }
        columns = view_columns(view, defs)
        _check_sort(sort, columns)
        active = render_filters.parse_active(active_filters or [], view)
        shown, applied = await render_filters.load_filters(conn, wk, view, active)
        total, by_level = await _fetch_levels(
            conn,
            block_id,
            view["levels"],
            applied,
            Sort(sort, direction == "desc"),
            page,
            page_size,
        )
        ids = [r["id"] for rows in by_level for r in rows]
        projection = [c.slug for c in columns]
        values = await _load_values(conn, ids, projection) if projection else {}
    return ListViewRows(
        view_id=view_id,
        name=str(view["name"]).strip(),
        columns=columns,
        sort=sort,
        dir=direction,
        page=page,
        page_size=page_size,
        total=total,
        has_next=page * page_size < total,
        items=_assemble(by_level, values),
        filters=shown,
    )
