"""Données communes aux tests d'automates : un workspace, un bloc, un document."""

from __future__ import annotations

import uuid

import asyncpg


async def mk_ws_doc(pool: asyncpg.Pool) -> tuple[uuid.UUID, str, uuid.UUID]:
    slug = f"auto-ev-{uuid.uuid4().hex[:8]}"
    wk = await pool.fetchval(
        "INSERT INTO workspace (slug, label) VALUES ($1, $2) RETURNING workspace_technical_key",
        slug,
        "Auto Ev",
    )
    ft = await pool.fetchval(
        "INSERT INTO functional_type (slug, label, workspace_technical_key) "
        "VALUES ($1,$2,$3) RETURNING id",
        "t",
        "T",
        wk,
    )
    block = await pool.fetchval(
        "INSERT INTO data_block (slug, label, functional_type_ref, workspace_technical_key) "
        "VALUES ($1,$2,$3,$4) RETURNING id",
        "b",
        "B",
        ft,
        wk,
    )
    doc_id = await pool.fetchval(
        "INSERT INTO document (workspace_technical_key, data_block_ref, functional_type_ref, "
        "title, version) VALUES ($1,$2,$3,$4,1) RETURNING doc_technical_key",
        wk,
        block,
        ft,
        "Titre doc",
    )
    await pool.execute(
        "INSERT INTO document_version (document_ref, version_number, title, content) "
        "VALUES ($1, 1, $2, $3)",
        doc_id,
        "Titre doc",
        "Contenu du doc",
    )
    return wk, slug, doc_id
