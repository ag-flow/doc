"""Stockage des content schemas en base (F11 — Task 3).

Lecture par type de contenu (schéma par défaut d'une famille) ou par type
fonctionnel (schéma propre à un type). Écriture par `upsert_schema`, qui refuse
à l'ADMISSION tout schéma hors sous-ensemble (422) avant d'écrire : la frontière
d'API ne doit jamais accepter en base un schéma que les valideurs ne sauraient
pas appliquer.
"""

from __future__ import annotations

import json
import uuid
from typing import Any

import asyncpg
from fastapi import HTTPException

from docflow.content_schemas.compat import check_retro_compat
from docflow.content_schemas.model import ContentSchema
from docflow.content_schemas.subset import check_subset
from docflow.content_schemas.yaml_io import load_yaml_schema


def _row_to_schema(row: asyncpg.Record | None) -> ContentSchema | None:
    """Ligne `content_schema` → ContentSchema, ou None si absente.

    `json_schema` (jsonb) revient en texte via asyncpg : on le désérialise ici.
    """
    if row is None:
        return None
    raw = row["json_schema"]
    root = json.loads(raw) if isinstance(raw, str) else raw
    return ContentSchema(draft=row["draft"], root=root)


async def get_schema_for_content_type(
    conn: asyncpg.Connection, content_type: str
) -> ContentSchema | None:
    """Schéma PAR DÉFAUT d'une famille de codec (ref NULL). None si aucun."""
    row = await conn.fetchrow(
        "SELECT json_schema, draft FROM content_schema "
        "WHERE content_type = $1 AND functional_type_ref IS NULL",
        content_type,
    )
    return _row_to_schema(row)


async def get_schema_for_functional_type(
    conn: asyncpg.Connection, ft_id: uuid.UUID
) -> ContentSchema | None:
    """Schéma propre à un type fonctionnel. None si aucun."""
    row = await conn.fetchrow(
        "SELECT json_schema, draft FROM content_schema WHERE functional_type_ref = $1",
        ft_id,
    )
    return _row_to_schema(row)


def _reject_outside_subset(errors: list[Any]) -> None:
    """Traduit un refus d'admission en 422 structuré (mêmes `issues` que l'API contenu)."""
    raise HTTPException(
        status_code=422,
        detail={
            "code": "schema_outside_subset",
            "message": f"schéma hors sous-ensemble admissible ({len(errors)} erreur(s))",
            "issues": [{"path": e.path, "code": e.code, "message": e.message} for e in errors],
        },
    )


def _reject_if_breaking(old_raw: Any, new_root: dict[str, Any]) -> None:
    """Refuse (409) une évolution cassante vis-à-vis du schéma déjà en place."""
    old_root = json.loads(old_raw) if isinstance(old_raw, str) else old_raw
    breaking = check_retro_compat(old_root, new_root)
    if breaking:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "schema_breaking_change",
                "message": f"évolution cassante refusée ({len(breaking)} rupture(s))",
                "issues": [
                    {"path": e.path, "code": e.code, "message": e.message} for e in breaking
                ],
            },
        )


async def upsert_schema(
    conn: asyncpg.Connection,
    *,
    content_type: str,
    functional_type_ref: uuid.UUID | None,
    yaml_source: str,
    draft: str,
) -> uuid.UUID:
    """Crée ou met à jour le content schema d'une cible. Renvoie son id.

    Refuse (422) un schéma hors sous-ensemble AVANT toute écriture. La cible est
    soit un type fonctionnel (`functional_type_ref`), soit le défaut d'une
    famille (ref NULL, clé sur `content_type`). Une mise à jour incrémente
    `schema_version`.
    """
    root = load_yaml_schema(yaml_source)
    subset_errors = check_subset(root)
    if subset_errors:
        _reject_outside_subset(subset_errors)
    json_text = json.dumps(root, ensure_ascii=False)

    async with conn.transaction():
        existing = await _lock_existing(conn, content_type, functional_type_ref)
        if existing is None:
            new_id: uuid.UUID = await conn.fetchval(
                "INSERT INTO content_schema "
                "(content_type, functional_type_ref, yaml_source, json_schema, draft) "
                "VALUES ($1, $2, $3, $4::jsonb, $5) RETURNING id",
                content_type,
                functional_type_ref,
                yaml_source,
                json_text,
                draft,
            )
            return new_id
        _reject_if_breaking(existing["json_schema"], root)
        await conn.execute(
            "UPDATE content_schema SET content_type = $2, yaml_source = $3, "
            "json_schema = $4::jsonb, draft = $5, schema_version = schema_version + 1 "
            "WHERE id = $1",
            existing["id"],
            content_type,
            yaml_source,
            json_text,
            draft,
        )
        schema_id: uuid.UUID = existing["id"]
        return schema_id


async def _lock_existing(
    conn: asyncpg.Connection, content_type: str, functional_type_ref: uuid.UUID | None
) -> asyncpg.Record | None:
    """Verrouille la ligne cible (FOR UPDATE) pour décider création vs mise à jour.

    Le verrou sérialise deux upserts concurrents sur la même cible, là où un
    simple SELECT puis INSERT laisserait passer un doublon.
    """
    if functional_type_ref is not None:
        return await conn.fetchrow(
            "SELECT id, json_schema FROM content_schema WHERE functional_type_ref = $1 FOR UPDATE",
            functional_type_ref,
        )
    return await conn.fetchrow(
        "SELECT id, json_schema FROM content_schema "
        "WHERE content_type = $1 AND functional_type_ref IS NULL FOR UPDATE",
        content_type,
    )
