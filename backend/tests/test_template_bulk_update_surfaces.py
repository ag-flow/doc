"""Mise à jour groupée des templates : surfaces REST (`/api/me/template-updates`) et MCP.

Le comportement (périmètre, ordre, règle prudente, robustesse) est couvert par
`test_template_bulk_update.py` ; ici, ce que les surfaces ajoutent : droits
(401, clé API non admin 403), validation du corps, et le parcours de bout en bout.
"""

from __future__ import annotations

import asyncio
import json
import pathlib
import shutil
import uuid
from collections.abc import Sequence
from typing import Any

import asyncpg
import pytest
from fastapi.testclient import TestClient
from mcp.types import CallToolResult

import docflow.templates.router as tr
from docflow.app import app
from docflow.mcp.server import _call_tool, configure
from docflow.mcp.session import McpSession, reset_current_session, set_current_session
from docflow.schemas.auth import AuthUser
from docflow.templates import catalog
from docflow.templates.importer import run_import
from tests.bulk_update_helpers import insert_user
from tests.list_view_helpers import variant

_PW = "bulkupd_pw_123456"
_WS = "bus-ws"
_BASE = "/api/me/template-updates"
_REF = {"workspace": _WS, "template": "vues-demo", "from_version": 1, "to_version": 2}


@pytest.fixture()
def lib(
    tmp_path: pathlib.Path,
    monkeypatch: pytest.MonkeyPatch,
    views_fixtures_dir: pathlib.Path,
    test_schema_url: str,
    clean_admin_users: None,
) -> pathlib.Path:
    dest = tmp_path / "lib"
    shutil.copytree(views_fixtures_dir, dest)
    monkeypatch.setattr(tr, "_TEMPLATES_DIR", dest)
    monkeypatch.setattr(catalog, "TEMPLATES_DIR", dest)
    monkeypatch.setenv("DATABASE_URL", test_schema_url)
    monkeypatch.setenv("JWT_SECRET", "test_jwt_bulk_update")
    _sql(test_schema_url, "DELETE FROM workspace WHERE slug LIKE 'bus-%'")
    return dest


def _sql(url: str, query: str, *args: object) -> Any:
    async def _run() -> Any:
        conn = await asyncpg.connect(url)
        try:
            return await conn.fetchval(query, *args)
        finally:
            await conn.close()

    return asyncio.run(_run())


def _login(client: TestClient) -> dict[str, str]:
    client.post(
        "/api/setup/init-admin",
        json={"username": "bulkupd", "email": "bulkupd@example.com", "password": _PW},
    )
    r = client.post("/api/auth/login", json={"username": "bulkupd", "password": _PW})
    assert r.status_code == 200, r.text
    token = client.cookies.get("docflow_session")
    client.cookies.clear()
    assert token is not None
    return {"docflow_session": token}


def _owned_workspace_at_v1(client: TestClient, me: dict[str, str]) -> None:
    """Workspace créé par l'utilisateur (donc à lui), `vues-demo` v1 importé."""
    r = client.post("/api/workspaces", json={"slug": _WS, "label": "Bulk"}, cookies=me)
    assert r.status_code == 201, r.text
    r = client.post(
        f"/api/workspaces/{_WS}/templates/import", json={"template": "vues-demo"}, cookies=me
    )
    assert r.status_code == 200, r.text


def _key(client: TestClient, me: dict[str, str], *, admin: bool) -> dict[str, str]:
    name = f"bulk-{'admin' if admin else 'normal'}"
    p = client.post("/api/user/api-profiles", json={"name": name, "is_admin": admin}, cookies=me)
    assert p.status_code == 201, p.text
    k = client.post(
        "/api/user/api-keys", json={"profile_id": p.json()["id"], "label": name}, cookies=me
    )
    assert k.status_code == 201, k.text
    return {"Authorization": f"Bearer {k.json()['key']}"}


def _imported(url: str) -> int:
    return int(
        _sql(
            url,
            "SELECT i.version FROM workspace_template_import i JOIN workspace w"
            " ON w.workspace_technical_key = i.workspace_technical_key"
            " WHERE w.slug = $1 AND i.template = 'vues-demo'",
            _WS,
        )
    )


# ── REST ────────────────────────────────────────────────────────────────────


def test_rest_parcours_complet(lib: pathlib.Path, test_schema_url: str) -> None:
    with TestClient(app) as client:
        me = _login(client)
        _owned_workspace_at_v1(client, me)
        assert client.get(_BASE, cookies=me).json() == []
        variant(lib, version=2)

        listed = client.get(_BASE, cookies=me)
        assert listed.status_code == 200, listed.text
        assert [(i["workspace"], i["from_version"], i["to_version"]) for i in listed.json()] == [
            (_WS, 1, 2)
        ]
        preview = client.get(f"{_BASE}/preview", cookies=me)
        assert preview.status_code == 200, preview.text
        assert [r["status"] for r in preview.json()] == ["ready"]
        assert _imported(test_schema_url) == 1  # l'aperçu n'écrit rien

        done = client.post(f"{_BASE}/apply", json={"items": [_REF]}, cookies=me)
        assert done.status_code == 200, done.text
        assert [r["status"] for r in done.json()] == ["updated"]
        assert _imported(test_schema_url) == 2
        assert client.get(_BASE, cookies=me).json() == []


@pytest.mark.parametrize(
    "items",
    [
        [_REF, _REF],  # doublon
        [{**_REF, "to_version": 1}],  # pas plus récente
        [{**_REF, "workspace": "Pas Un Slug"}],
        [{**_REF, "inattendu": 1}],
    ],
)
def test_rest_corps_invalide_refuse(lib: pathlib.Path, items: list[dict[str, Any]]) -> None:
    with TestClient(app) as client:
        me = _login(client)
        r = client.post(f"{_BASE}/apply", json={"items": items}, cookies=me)
        assert r.status_code == 422, r.text


def test_rest_droits(lib: pathlib.Path) -> None:
    with TestClient(app) as client:
        for path in ("", "/preview"):
            assert client.get(f"{_BASE}{path}").status_code == 401
        assert client.post(f"{_BASE}/apply", json={"items": []}).status_code == 401

        me = _login(client)
        normal, full = _key(client, me, admin=False), _key(client, me, admin=True)
        for path in ("", "/preview"):
            assert client.get(f"{_BASE}{path}", headers=normal).status_code == 403
            assert client.get(f"{_BASE}{path}", headers=full).status_code == 200
        r = client.post(f"{_BASE}/apply", json={"items": []}, headers=normal)
        assert r.status_code == 403
        r = client.post(f"{_BASE}/apply", json={"items": []}, headers=full)
        assert (r.status_code, r.json()) == (200, [])


# ── MCP ─────────────────────────────────────────────────────────────────────


def _payload(result: Sequence[Any] | CallToolResult) -> Any:
    """JSON d'une réponse d'outil ; une erreur arrive enveloppée (`isError`)."""
    content = result.content if isinstance(result, CallToolResult) else result
    return json.loads(content[0].text)


async def _owner(pool: asyncpg.Pool) -> uuid.UUID:
    await pool.execute("DELETE FROM app_user WHERE email = 'bus-mcp@test.local'")
    uid = await insert_user(pool, "bus-mcp@test.local")
    await pool.execute(
        "INSERT INTO workspace (slug, label, owner_id) VALUES ($1, 'Bulk MCP', $2)", _WS, uid
    )
    return uid


def _session(uid: uuid.UUID, **key: Any) -> McpSession:
    user = AuthUser(
        id=uid,
        email="bus-mcp@test.local",
        label="bus",
        is_admin=False,
        validated=True,
        disabled=False,
    )
    return McpSession(user=user, **key)


async def test_mcp_apercu_puis_execution(db_pool: asyncpg.Pool, lib: pathlib.Path) -> None:
    configure(db_pool)
    uid = await _owner(db_pool)
    try:
        v1 = variant(lib, version=1)
        await run_import(db_pool, _WS, v1.template, views=v1.views)
        variant(lib, version=2)
        token = set_current_session(_session(uid))
        try:
            seen = _payload(await _call_tool("preview_template_updates", {}))
            assert [(r["workspace"], r["status"]) for r in seen] == [(_WS, "ready")]
            done = _payload(await _call_tool("apply_template_updates", {"items": [_REF]}))
            assert [r["status"] for r in done] == ["updated"]
            bad = _payload(await _call_tool("apply_template_updates", {"items": [_REF, _REF]}))
            assert bad["error_code"] == "invalid"
        finally:
            reset_current_session(token)
    finally:
        await db_pool.execute("DELETE FROM workspace WHERE slug = $1", _WS)
        await db_pool.execute("DELETE FROM app_user WHERE id = $1", uid)


async def test_mcp_cle_non_admin_refusee(db_pool: asyncpg.Pool, lib: pathlib.Path) -> None:
    configure(db_pool)
    uid = await _owner(db_pool)
    try:
        token = set_current_session(_session(uid, api_key_scopes=[], api_key_admin=False))
        try:
            for name, args in (
                ("preview_template_updates", {}),
                ("apply_template_updates", {"items": []}),
            ):
                assert _payload(await _call_tool(name, args))["error_code"] == "forbidden"
        finally:
            reset_current_session(token)
    finally:
        await db_pool.execute("DELETE FROM workspace WHERE slug = $1", _WS)
        await db_pool.execute("DELETE FROM app_user WHERE id = $1", uid)
