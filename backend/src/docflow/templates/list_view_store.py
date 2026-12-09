"""Accès SQL du dépôt de vues par un template (T5) — tables I3 et I4, blocs, vues.

Toutes les fonctions prennent la connexion de l'appelant et n'ouvrent aucune
transaction : elles s'exécutent dans celle de l'import ou de la création de bloc.
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from dataclasses import dataclass

import asyncpg

from docflow.templates.bundle import TemplateView
from docflow.templates.list_view_plan import Trace


@dataclass(frozen=True)
class BlockRef:
    id: uuid.UUID
    slug: str
    type_slug: str


# ── I3 : copie au workspace des vues de la version importée ─────────────────


async def replace_workspace_copy(
    conn: asyncpg.Connection, wk: uuid.UUID, template_slug: str, views: Sequence[TemplateView]
) -> None:
    """La copie devient exactement les vues de la version importée (vide si aucune)."""
    await conn.execute(
        "DELETE FROM workspace_template_list_view"
        " WHERE workspace_technical_key = $1 AND template = $2",
        wk,
        template_slug,
    )
    await conn.executemany(
        "INSERT INTO workspace_template_list_view"
        " (workspace_technical_key, template, view_slug, position, content, content_hash)"
        " VALUES ($1, $2, $3, $4, $5, $6)",
        [(wk, template_slug, v.slug, pos, v.content, v.fingerprint) for pos, v in enumerate(views)],
    )


async def workspace_copy(
    conn: asyncpg.Connection, wk: uuid.UUID, template_slug: str
) -> list[tuple[str, str]]:
    """(slug, contenu) des vues copiées pour ce template, dans l'ordre de `list_views`."""
    rows = await conn.fetch(
        "SELECT view_slug, content FROM workspace_template_list_view"
        " WHERE workspace_technical_key = $1 AND template = $2 ORDER BY position",
        wk,
        template_slug,
    )
    return [(r["view_slug"], r["content"]) for r in rows]


# ── Blocs et types ──────────────────────────────────────────────────────────


async def template_blocks(
    conn: asyncpg.Connection, wk: uuid.UUID, template_slug: str, type_slugs: list[str]
) -> list[BlockRef]:
    """Blocs dont le type vient du template (`source_template`).

    Un type du template encore sans provenance compte aussi : l'import va
    l'estampiller, et un `dry_run` doit annoncer le même plan que l'import réel."""
    rows = await conn.fetch(
        "SELECT b.id, b.slug, ft.slug AS type_slug"
        " FROM data_block b JOIN functional_type ft ON ft.id = b.functional_type_ref"
        " WHERE b.workspace_technical_key = $1"
        "   AND (ft.source_template = $2"
        "        OR (ft.source_template IS NULL AND ft.slug = ANY($3::text[])))"
        " ORDER BY b.slug",
        wk,
        template_slug,
        type_slugs,
    )
    return [BlockRef(r["id"], r["slug"], r["type_slug"]) for r in rows]


async def block_with_template(
    conn: asyncpg.Connection, block_id: uuid.UUID
) -> tuple[BlockRef, str | None]:
    """Le bloc et le template de son type (None : type sans provenance)."""
    row = await conn.fetchrow(
        "SELECT b.id, b.slug, ft.slug AS type_slug, ft.source_template"
        " FROM data_block b JOIN functional_type ft ON ft.id = b.functional_type_ref"
        " WHERE b.id = $1",
        block_id,
    )
    assert row is not None, f"bloc {block_id} introuvable"
    return BlockRef(row["id"], row["slug"], row["type_slug"]), row["source_template"]


async def type_parents(conn: asyncpg.Connection, wk: uuid.UUID) -> dict[str, str | None]:
    """{slug de type: slug de son parent} pour tout le workspace."""
    rows = await conn.fetch(
        "SELECT ft.slug, p.slug AS parent_slug FROM functional_type ft"
        " LEFT JOIN functional_type p ON p.id = ft.parent"
        " WHERE ft.workspace_technical_key = $1",
        wk,
    )
    return {r["slug"]: r["parent_slug"] for r in rows}


# ── Vues présentes dans les blocs ───────────────────────────────────────────


async def view_slugs(
    conn: asyncpg.Connection, block_ids: list[uuid.UUID]
) -> dict[tuple[uuid.UUID, str], uuid.UUID]:
    """{(bloc, slug): document} des vues de ces blocs qui portent un slug."""
    rows = await conn.fetch(
        "SELECT data_block_ref, slug, doc_technical_key FROM document"
        " WHERE data_block_ref = ANY($1::uuid[]) AND is_list_view AND slug IS NOT NULL",
        block_ids,
    )
    return {(r["data_block_ref"], r["slug"]): r["doc_technical_key"] for r in rows}


async def current_views(
    conn: asyncpg.Connection, doc_ids: list[uuid.UUID]
) -> dict[uuid.UUID, tuple[str | None, str | None]]:
    """{document: (slug, contenu courant)} — le contenu à `document.version`."""
    rows = await conn.fetch(
        "SELECT d.doc_technical_key AS id, d.slug, v.content FROM document d"
        " LEFT JOIN document_version v"
        "   ON v.document_ref = d.doc_technical_key AND v.version_number = d.version"
        " WHERE d.doc_technical_key = ANY($1::uuid[])",
        doc_ids,
    )
    return {r["id"]: (r["slug"], r["content"]) for r in rows}


async def manual_view_holds_slug(
    conn: asyncpg.Connection, block_id: uuid.UUID, slug: str, template_slug: str
) -> bool:
    """Une vue du bloc porte ce slug et ne vient d'aucun dépôt de CE template.

    Un dépôt du template peut porter un slug suffixé (`backlog-2`) : ce n'est pas
    une vue faite main, même quand le slug propre d'une autre de ses vues l'égale."""
    return bool(
        await conn.fetchval(
            "SELECT 1 FROM document d"
            " WHERE d.data_block_ref = $1 AND d.is_list_view AND d.slug = $2"
            "   AND NOT EXISTS ("
            "     SELECT 1 FROM template_list_view_deposit t"
            "     WHERE t.data_block_ref = d.data_block_ref AND t.template = $3"
            "       AND t.document_ref = d.doc_technical_key)"
            " LIMIT 1",
            block_id,
            slug,
            template_slug,
        )
    )


# ── I4 : traces de dépôt ────────────────────────────────────────────────────


async def traces(
    conn: asyncpg.Connection, block_ids: list[uuid.UUID], template_slug: str
) -> dict[tuple[uuid.UUID, str], Trace]:
    rows = await conn.fetch(
        "SELECT id, data_block_ref, view_slug, document_ref, deposited_hash"
        " FROM template_list_view_deposit"
        " WHERE data_block_ref = ANY($1::uuid[]) AND template = $2",
        block_ids,
        template_slug,
    )
    return {
        (r["data_block_ref"], r["view_slug"]): Trace(
            r["id"], r["document_ref"], r["deposited_hash"]
        )
        for r in rows
    }


async def save_trace(
    conn: asyncpg.Connection,
    wk: uuid.UUID,
    block_id: uuid.UUID,
    template_slug: str,
    view_slug: str,
    doc_id: uuid.UUID,
    fingerprint: str,
) -> None:
    """Pose (dépôt) ou réancre (remise) la trace d'une vue sur son document."""
    await conn.execute(
        "INSERT INTO template_list_view_deposit"
        " (workspace_technical_key, data_block_ref, template, view_slug, document_ref,"
        "  deposited_hash)"
        " VALUES ($1, $2, $3, $4, $5, $6)"
        " ON CONFLICT (data_block_ref, template, view_slug) DO UPDATE"
        " SET document_ref = EXCLUDED.document_ref,"
        "     deposited_hash = EXCLUDED.deposited_hash, updated_at = now()",
        wk,
        block_id,
        template_slug,
        view_slug,
        doc_id,
        fingerprint,
    )


async def set_trace_hash(conn: asyncpg.Connection, trace_id: uuid.UUID, fingerprint: str) -> None:
    await conn.execute(
        "UPDATE template_list_view_deposit SET deposited_hash = $2, updated_at = now()"
        " WHERE id = $1",
        trace_id,
        fingerprint,
    )
