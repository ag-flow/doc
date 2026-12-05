"""F11 — table content_schema, store et seed du schéma MLD (Task 3)."""

from __future__ import annotations

import asyncpg
import pytest
from fastapi import HTTPException

from docflow.content_schemas.store import (
    get_schema_for_content_type,
    get_schema_for_functional_type,
    upsert_schema,
)

_VALID_YAML = """\
$schema: https://json-schema.org/draft/2020-12/schema
type: object
required:
  - name
properties:
  name:
    type: string
"""

_ONEOF_YAML = """\
$schema: https://json-schema.org/draft/2020-12/schema
type: object
oneOf:
  - type: string
"""


async def test_migration_seeds_table_schema(db_pool: asyncpg.Pool) -> None:
    async with db_pool.acquire() as conn:
        cs = await get_schema_for_content_type(conn, "table-schema")
    assert cs is not None
    assert cs.draft == "2020-12"
    assert cs.root["type"] == "object"
    assert cs.root["properties"]["fields"]["type"] == "array"


async def test_upsert_round_trip(db_pool: asyncpg.Pool) -> None:
    async with db_pool.acquire() as conn:
        new_id = await upsert_schema(
            conn,
            content_type="rt-schema",
            functional_type_ref=None,
            yaml_source=_VALID_YAML,
            draft="2020-12",
        )
        assert new_id is not None
        cs = await get_schema_for_content_type(conn, "rt-schema")
    assert cs is not None
    assert cs.draft == "2020-12"
    assert cs.root["properties"]["name"]["type"] == "string"


async def test_upsert_bumps_version_on_update(db_pool: asyncpg.Pool) -> None:
    async with db_pool.acquire() as conn:
        first = await upsert_schema(
            conn,
            content_type="bump-schema",
            functional_type_ref=None,
            yaml_source=_VALID_YAML,
            draft="2020-12",
        )
        second = await upsert_schema(
            conn,
            content_type="bump-schema",
            functional_type_ref=None,
            yaml_source=_VALID_YAML,
            draft="2020-12",
        )
        version = await conn.fetchval(
            "SELECT schema_version FROM content_schema WHERE id = $1", second
        )
    assert first == second  # même ligne mise à jour, pas un doublon
    assert version == 2


async def test_upsert_binds_to_functional_type(
    db_pool: asyncpg.Pool, test_block: dict[str, object]
) -> None:
    ft_id = test_block["type_id"]
    async with db_pool.acquire() as conn:
        await upsert_schema(
            conn,
            content_type="ft-bound",
            functional_type_ref=ft_id,  # type: ignore[arg-type]
            yaml_source=_VALID_YAML,
            draft="2020-12",
        )
        cs = await get_schema_for_functional_type(conn, ft_id)  # type: ignore[arg-type]
    assert cs is not None
    assert cs.root["type"] == "object"


_BREAKING_YAML = """\
$schema: https://json-schema.org/draft/2020-12/schema
type: object
required:
  - name
  - extra
properties:
  name:
    type: string
  extra:
    type: string
"""


async def test_upsert_rejects_breaking_change_with_409(db_pool: asyncpg.Pool) -> None:
    async with db_pool.acquire() as conn:
        await upsert_schema(
            conn,
            content_type="breakme",
            functional_type_ref=None,
            yaml_source=_VALID_YAML,
            draft="2020-12",
        )
        with pytest.raises(HTTPException) as exc:
            await upsert_schema(
                conn,
                content_type="breakme",
                functional_type_ref=None,
                yaml_source=_BREAKING_YAML,  # `extra` devient requis sans défaut
                draft="2020-12",
            )
    assert exc.value.status_code == 409


async def test_upsert_rejects_schema_outside_subset(db_pool: asyncpg.Pool) -> None:
    with pytest.raises(HTTPException) as exc:
        async with db_pool.acquire() as conn:
            await upsert_schema(
                conn,
                content_type="bad-schema",
                functional_type_ref=None,
                yaml_source=_ONEOF_YAML,
                draft="2020-12",
            )
    assert exc.value.status_code == 422
