"""Vues de liste d'un bloc — service (épic Vues de liste, T4).

Une vue de liste EST un document (`type='list-view'`, `is_list_view=true`,
`functional_type_ref=NULL`, à la racine du bloc). Ce service la crée et liste les
vues d'un bloc. Volontairement SANS événement d'outbox : une vue n'est pas un
objet métier, elle ne doit déclencher aucun automate `document.*`.

Distinct de `docflow.views` (table `saved_view`, filtres/tri enregistrés) :
coexistence voulue, aucune réutilisation croisée.
"""

from __future__ import annotations

import datetime
import uuid

import asyncpg
from fastapi import HTTPException
from pydantic import BaseModel

from docflow.db.helpers import require_workspace
from docflow.documents.block_query import _resolve_block
from docflow.documents.list_view_validation import ensure_list_view_valid
from docflow.documents.version_writes import insert_document_version


class ListViewOut(BaseModel):
    id: uuid.UUID
    title: str
    slug: str | None
    updated_at: datetime.datetime


class ListViewCreate(BaseModel):
    model_config = {"extra": "forbid"}

    title: str
    slug: str | None = None
    content: str


_SELECT_VIEWS = """
SELECT doc_technical_key AS id, title, slug, updated_at
FROM document
WHERE data_block_ref = $1 AND is_list_view
ORDER BY title, doc_technical_key
"""

_INSERT_VIEW = """
INSERT INTO document
    (title, type, functional_type_ref, parent, workspace_technical_key,
     data_block_ref, slug, is_list_view, updated_by)
VALUES ($1, 'list-view', NULL, NULL, $2, $3, $4, true, $5)
RETURNING doc_technical_key AS id, title, slug, updated_at
"""


async def list_block_views(pool: asyncpg.Pool, ws_slug: str, block_slug: str) -> list[ListViewOut]:
    """Toutes les vues de liste d'un bloc (jamais ses objets)."""
    async with pool.acquire() as conn:
        wk = await require_workspace(conn, ws_slug)
        block_id = await _resolve_block(conn, wk, block_slug)
        rows = await conn.fetch(_SELECT_VIEWS, block_id)
    return [ListViewOut(**dict(r)) for r in rows]


async def create_block_view(
    pool: asyncpg.Pool,
    ws_slug: str,
    block_slug: str,
    data: ListViewCreate,
    author: str | None,
) -> ListViewOut:
    """Crée une vue de liste dans un bloc. 422 si invalide, 409 si slug dupliqué."""
    async with pool.acquire() as conn:
        wk = await require_workspace(conn, ws_slug, allow_archived=False)
        block_id = await _resolve_block(conn, wk, block_slug)
        await ensure_list_view_valid(conn, ws_slug, data.content)
        async with conn.transaction():
            try:
                row = await conn.fetchrow(_INSERT_VIEW, data.title, wk, block_id, data.slug, author)
            except asyncpg.UniqueViolationError as exc:
                raise HTTPException(
                    status_code=409,
                    detail=f"slug '{data.slug}' déjà utilisé dans ce bloc",
                ) from exc
            assert row is not None
            await insert_document_version(conn, row["id"], 1, data.title, data.content)
    return ListViewOut(**dict(row))
