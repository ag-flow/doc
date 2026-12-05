"""F11 — endpoint de lecture d'un content schema (Task 8).

Contrat consommé par le front : la surface `table-schema` lit son vocabulaire
(types, cardinalités) depuis le schéma stocké plutôt que de le câbler.
"""

from __future__ import annotations

import asyncio

import asyncpg
import pytest
from fastapi.testclient import TestClient

from docflow.app import app

_JWT_SECRET = "test_jwt_content_schema_api"
_ADMIN = "cs-admin@example.com"
_PW = "cs_pw_12345678"

_VALID_YAML = """\
$schema: https://json-schema.org/draft/2020-12/schema
type: object
required:
  - name
properties:
  name:
    type: string
  fields:
    type: array
    items:
      type: object
      properties:
        type:
          type: string
          enum:
            - string
            - uuid
"""


def _client(monkeypatch: pytest.MonkeyPatch, test_schema_url: str) -> TestClient:
    monkeypatch.setenv("DATABASE_URL", test_schema_url)
    monkeypatch.setenv("JWT_SECRET", _JWT_SECRET)
    return TestClient(app)


def _login_admin(client: TestClient) -> dict[str, str]:
    client.post(
        "/api/setup/init-admin",
        json={"username": "csadmin", "email": _ADMIN, "password": _PW},
    )
    client.post("/api/auth/login", json={"username": "csadmin", "password": _PW})
    admin = {"docflow_session": client.cookies.get("docflow_session")}
    client.cookies.clear()
    return admin


def _seed(test_schema_url: str, content_type: str) -> None:
    """Dépose un content schema connu (clean_admin_users purge le seed de session)."""
    from docflow.content_schemas.store import upsert_schema

    async def _do() -> None:
        conn = await asyncpg.connect(test_schema_url)
        try:
            await upsert_schema(
                conn,
                content_type=content_type,
                functional_type_ref=None,
                yaml_source=_VALID_YAML,
                draft="2020-12",
            )
        finally:
            await conn.close()

    asyncio.run(_do())


def test_get_content_schema_returns_stored_vocab(
    monkeypatch: pytest.MonkeyPatch, test_schema_url: str, clean_admin_users: None
) -> None:
    with _client(monkeypatch, test_schema_url) as client:
        admin = _login_admin(client)
        _seed(test_schema_url, "api-table-schema")

        r = client.get("/api/content-schemas/api-table-schema", cookies=admin)
        assert r.status_code == 200
        body = r.json()
        assert body["content_type"] == "api-table-schema"
        assert body["draft"] == "2020-12"
        types = body["json_schema"]["properties"]["fields"]["items"]["properties"]["type"]["enum"]
        assert types == ["string", "uuid"]


def test_get_unknown_content_schema_is_404(
    monkeypatch: pytest.MonkeyPatch, test_schema_url: str, clean_admin_users: None
) -> None:
    with _client(monkeypatch, test_schema_url) as client:
        admin = _login_admin(client)
        assert client.get("/api/content-schemas/nexistepas", cookies=admin).status_code == 404


def test_get_content_schema_requires_auth(
    monkeypatch: pytest.MonkeyPatch, test_schema_url: str, clean_admin_users: None
) -> None:
    with _client(monkeypatch, test_schema_url) as client:
        assert client.get("/api/content-schemas/api-table-schema").status_code == 401
