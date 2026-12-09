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
from pydantic import BaseModel, field_validator

from docflow.codecs.list_view import CONTENT_TYPE
from docflow.db.helpers import require_workspace
from docflow.documents.block_query import _resolve_block
from docflow.documents.list_view_validation import ensure_list_view_valid
from docflow.documents.slug import validate_document_slug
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

    @field_validator("slug")
    @classmethod
    def _slug_valid(cls, v: str | None) -> str | None:
        # Une vue est un document racine : son slug suit la règle des documents,
        # validée AVANT tout usage comme identifiant.
        return None if v is None else validate_document_slug(v)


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
VALUES ($1, $6, NULL, NULL, $2, $3, $4, true, $5)
RETURNING doc_technical_key AS id, title, slug, updated_at
"""

_BUMP_VIEW = """
UPDATE document
SET version = version + 1, title = $2, updated_at = now(),
    updated_by = coalesce($3, updated_by)
WHERE doc_technical_key = $1 AND is_list_view
RETURNING version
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
                row = await insert_list_view(
                    conn, wk, block_id, data.title, data.slug, data.content, author
                )
            except asyncpg.UniqueViolationError as exc:
                # Une vue est un document RACINE : son slug est unique dans tout le
                # workspace (index `document_slug_root_uix`), pas seulement dans le bloc.
                raise HTTPException(
                    status_code=409,
                    detail=(
                        f"slug '{data.slug}' déjà utilisé par un document racine de ce"
                        " workspace (une vue de liste en est un)"
                    ),
                ) from exc
    return ListViewOut(**dict(row))


async def insert_list_view(
    conn: asyncpg.Connection,
    wk: uuid.UUID,
    block_id: uuid.UUID,
    title: str,
    slug: str | None,
    content: str,
    author: str | None,
) -> asyncpg.Record:
    """Insère une vue (document + révision 1) sur la connexion de l'appelant.

    Primitive SANS transaction ni validation : l'appelant ouvre la transaction de
    son opération (création de vue, import de template) et a validé la vue."""
    row = await conn.fetchrow(_INSERT_VIEW, title, wk, block_id, slug, author, CONTENT_TYPE)
    assert row is not None
    await insert_document_version(conn, row["id"], 1, title, content)
    return row


async def replace_list_view(
    conn: asyncpg.Connection, doc_id: uuid.UUID, title: str, content: str, author: str | None
) -> int:
    """Nouvelle révision d'une vue existante (écrasement par un template). Rend le
    numéro de version écrit. Même contrat que `insert_list_view` : ni transaction
    ni validation ici."""
    version: int | None = await conn.fetchval(_BUMP_VIEW, doc_id, title, author)
    assert version is not None, f"vue {doc_id} introuvable"
    await insert_document_version(conn, doc_id, version, title, content)
    return version
