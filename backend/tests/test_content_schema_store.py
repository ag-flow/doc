"""F11 — table content_schema, store et seed du schéma MLD (Task 3)."""

from __future__ import annotations

import os
from collections.abc import AsyncIterator

import asyncpg
import pytest
from fastapi import HTTPException

from docflow.content_schemas.store import (
    get_schema_for_content_type,
    get_schema_for_functional_type,
    upsert_schema,
)
from docflow.db.apply import apply


@pytest.fixture()
async def seeded_conn() -> AsyncIterator[asyncpg.Connection]:
    """Connexion sur un schéma FRAÎCHEMENT migré, isolé du schéma de session.

    Le seed `table-schema` (migration 0085) est de la donnée de référence. Dans
    le schéma de session partagé, un `TRUNCATE app_user CASCADE` (fixture
    `clean_admin_users`) le purge via la chaîne de FK, et la migration déjà
    appliquée ne le réinsère pas. On vérifie donc le seed sur un schéma neuf.
    """
    base = os.environ.get("DATABASE_URL", "")
    if not base:
        pytest.skip("DATABASE_URL not set — skipping DB integration tests")
    schema = "docflow_cs_seed_test"
    admin: asyncpg.Connection = await asyncpg.connect(base)
    await admin.execute(f"DROP SCHEMA IF EXISTS {schema} CASCADE")
    await admin.execute(f"CREATE SCHEMA {schema}")
    await admin.close()
    sep = "&" if "?" in base else "?"
    dsn = f"{base}{sep}options=-csearch_path%3D{schema}%2Cpublic"
    pool: asyncpg.Pool = await asyncpg.create_pool(dsn=dsn, min_size=1, max_size=1)  # type: ignore[assignment]
    await apply(pool)
    try:
        async with pool.acquire() as conn:
            yield conn
    finally:
        await pool.close()
        admin = await asyncpg.connect(base)
        await admin.execute(f"DROP SCHEMA IF EXISTS {schema} CASCADE")
        await admin.close()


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


async def test_migration_seeds_table_schema(seeded_conn: asyncpg.Connection) -> None:
    cs = await get_schema_for_content_type(seeded_conn, "table-schema")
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
