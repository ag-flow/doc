"""API REST des vues de liste d'un bloc (épic Vues de liste, T4)."""

from __future__ import annotations

import asyncio

import asyncpg
import pytest
from fastapi.testclient import TestClient

from docflow.app import app

_JWT = "test_jwt_list_views"
_ADMIN = "lv-admin@example.com"
_USER = "lv-user@example.com"
_PW = "lv_pw_12345678"
_WS = "lv-ws"
_BLK = "lv-blk"
_BLK2 = "lv-blk2"

_VALID = "name: V\nlevels:\n  - in: [ty]\n"
_INVALID = "name: V\nlevels:\n  - in: [nexistepas]\n"


def _client(monkeypatch: pytest.MonkeyPatch, test_schema_url: str) -> TestClient:
    monkeypatch.setenv("DATABASE_URL", test_schema_url)
    monkeypatch.setenv("JWT_SECRET", _JWT)
    return TestClient(app)


def _login(client: TestClient, username: str) -> dict[str, str]:
    client.post("/api/auth/login", json={"username": username, "password": _PW})
    cookie = {"docflow_session": client.cookies.get("docflow_session")}
    client.cookies.clear()
    return cookie


def _setup(client: TestClient, test_schema_url: str) -> tuple[dict[str, str], dict[str, str]]:
    client.post(
        "/api/setup/init-admin", json={"username": "lvadmin", "email": _ADMIN, "password": _PW}
    )
    admin = _login(client, "lvadmin")
    client.post(
        "/api/admin/users",
        json={"email": _USER, "label": "LV User", "password": _PW},
        cookies=admin,
    )

    async def _seed() -> None:
        conn = await asyncpg.connect(test_schema_url)
        try:
            await conn.execute(
                "UPDATE app_user SET validated = true, disabled = false WHERE email = $1", _USER
            )
            wk = await conn.fetchval(
                "INSERT INTO workspace (slug, label) VALUES ($1, 'LV') "
                "RETURNING workspace_technical_key",
                _WS,
            )
            ty = await conn.fetchval(
                "INSERT INTO functional_type (slug, label, workspace_technical_key) "
                "VALUES ('ty', 'Ty', $1) RETURNING id",
                wk,
            )
            for blk in (_BLK, _BLK2):
                await conn.execute(
                    "INSERT INTO data_block "
                    "(slug, label, functional_type_ref, workspace_technical_key) "
                    "VALUES ($1, $1, $2, $3)",
                    blk,
                    ty,
                    wk,
                )
        finally:
            await conn.close()

    asyncio.run(_seed())
    user = _login(client, _USER.split("@")[0])
    return admin, user


def _base(blk: str = _BLK) -> str:
    return f"/api/workspaces/{_WS}/blocks/{blk}/list-views"


def test_creer_puis_lister(
    monkeypatch: pytest.MonkeyPatch, test_schema_url: str, clean_admin_users: None
) -> None:
    with _client(monkeypatch, test_schema_url) as client:
        admin, _ = _setup(client, test_schema_url)
        assert client.get(_base(), cookies=admin).json() == []  # bloc sans vue
        r = client.post(_base(), json={"title": "Ma vue", "content": _VALID}, cookies=admin)
        assert r.status_code == 201, r.text
        listed = client.get(_base(), cookies=admin).json()
        assert [v["title"] for v in listed] == ["Ma vue"]


def test_vue_invalide_422(
    monkeypatch: pytest.MonkeyPatch, test_schema_url: str, clean_admin_users: None
) -> None:
    with _client(monkeypatch, test_schema_url) as client:
        admin, _ = _setup(client, test_schema_url)
        r = client.post(_base(), json={"title": "V", "content": _INVALID}, cookies=admin)
        assert r.status_code == 422


def test_vue_absente_des_objets(
    monkeypatch: pytest.MonkeyPatch, test_schema_url: str, clean_admin_users: None
) -> None:
    with _client(monkeypatch, test_schema_url) as client:
        admin, _ = _setup(client, test_schema_url)
        client.post(_base(), json={"title": "V", "content": _VALID}, cookies=admin)
        tree = client.get(f"/api/workspaces/{_WS}/blocks/{_BLK}/tree", cookies=admin).json()
        assert tree["roots"] == [] and tree["total"] == 0


def test_slug_duplique_409(
    monkeypatch: pytest.MonkeyPatch, test_schema_url: str, clean_admin_users: None
) -> None:
    with _client(monkeypatch, test_schema_url) as client:
        admin, _ = _setup(client, test_schema_url)
        body = {"title": "V", "slug": "v1", "content": _VALID}
        assert client.post(_base(), json=body, cookies=admin).status_code == 201
        assert client.post(_base(), json=body, cookies=admin).status_code == 409


def test_supprimer_une_vue(
    monkeypatch: pytest.MonkeyPatch, test_schema_url: str, clean_admin_users: None
) -> None:
    with _client(monkeypatch, test_schema_url) as client:
        admin, _ = _setup(client, test_schema_url)
        vid = client.post(_base(), json={"title": "V", "content": _VALID}, cookies=admin).json()[
            "id"
        ]
        assert client.delete(
            f"/api/workspaces/{_WS}/documents/{vid}", cookies=admin
        ).status_code in (200, 204)
        assert client.get(_base(), cookies=admin).json() == []


def test_vues_independantes_par_bloc(
    monkeypatch: pytest.MonkeyPatch, test_schema_url: str, clean_admin_users: None
) -> None:
    with _client(monkeypatch, test_schema_url) as client:
        admin, _ = _setup(client, test_schema_url)
        client.post(_base(_BLK), json={"title": "A", "content": _VALID}, cookies=admin)
        assert client.get(_base(_BLK2), cookies=admin).json() == []


def test_droit_ecriture_requis(
    monkeypatch: pytest.MonkeyPatch, test_schema_url: str, clean_admin_users: None
) -> None:
    with _client(monkeypatch, test_schema_url) as client:
        _, user = _setup(client, test_schema_url)
        # Non authentifié → 401 (fail closed).
        assert client.post(_base(), json={"title": "V", "content": _VALID}).status_code == 401
        # Authentifié mais non membre du workspace → 404 (ne pas révéler l'existence).
        assert (
            client.post(_base(), json={"title": "V", "content": _VALID}, cookies=user).status_code
            == 404
        )
