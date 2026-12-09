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


# ── Rendu d'une vue : GET …/list-views/{id}/rows (T2) ─────────────────────────


def test_rendre_une_vue(
    monkeypatch: pytest.MonkeyPatch, test_schema_url: str, clean_admin_users: None
) -> None:
    with _client(monkeypatch, test_schema_url) as client:
        admin, _ = _setup(client, test_schema_url)
        vid = client.post(_base(), json={"title": "V", "content": _VALID}, cookies=admin).json()[
            "id"
        ]
        r = client.get(f"{_base()}/{vid}/rows", params={"dir": "desc"}, cookies=admin)
        assert r.status_code == 200, r.text
        body = r.json()
        assert (body["name"], body["sort"], body["dir"]) == ("V", "title", "desc")
        assert (body["total"], body["items"], body["has_next"]) == (0, [], False)


def test_rendre_une_vue_droits_et_parametres(
    monkeypatch: pytest.MonkeyPatch, test_schema_url: str, clean_admin_users: None
) -> None:
    with _client(monkeypatch, test_schema_url) as client:
        admin, user = _setup(client, test_schema_url)
        vid = client.post(_base(), json={"title": "V", "content": _VALID}, cookies=admin).json()[
            "id"
        ]
        url = f"{_base()}/{vid}/rows"
        assert client.get(url).status_code == 401  # fail closed
        assert client.get(url, cookies=user).status_code == 404  # non membre
        # Vue d'un autre bloc : introuvable dans celui-ci.
        assert client.get(f"{_base(_BLK2)}/{vid}/rows", cookies=admin).status_code == 404
        bad_params: tuple[dict[str, object], ...] = (
            {"page_size": 101},
            {"page": 0},
            {"dir": "up"},
            {"sort": "inconnu"},
            {"f": "0:x"},  # la vue ne déclare aucun filtre
        )
        for bad in bad_params:
            assert client.get(url, params=bad, cookies=admin).status_code == 422, bad


def test_rendre_une_vue_par_cle_api(
    monkeypatch: pytest.MonkeyPatch, test_schema_url: str, clean_admin_users: None
) -> None:
    """Une clé API en lecture seule sur le workspace rend une vue de ses blocs."""
    with _client(monkeypatch, test_schema_url) as client:
        admin, user = _setup(client, test_schema_url)

        async def _member() -> None:
            conn = await asyncpg.connect(test_schema_url)
            try:
                await conn.execute(
                    "INSERT INTO workspace_member (workspace_technical_key, user_id)"
                    " SELECT w.workspace_technical_key, u.id FROM workspace w, app_user u"
                    " WHERE w.slug = $1 AND u.email = $2",
                    _WS,
                    _USER,
                )
            finally:
                await conn.close()

        asyncio.run(_member())
        vid = client.post(_base(), json={"title": "V", "content": _VALID}, cookies=admin).json()[
            "id"
        ]
        pid = client.post("/api/user/api-profiles", json={"name": "lv"}, cookies=user).json()["id"]
        scope = {"workspace_slug": _WS, "block_slug": None, "read_only": True}
        r = client.put(
            f"/api/user/api-profiles/{pid}/scopes", json={"scopes": [scope]}, cookies=user
        )
        assert r.status_code == 200, r.text
        raw = client.post(
            "/api/user/api-keys", json={"profile_id": pid, "label": "lv"}, cookies=user
        ).json()["key"]
        key = {"Authorization": f"Bearer {raw}"}
        assert client.get(f"{_base()}/{vid}/rows", headers=key).status_code == 200


_WITH_TAGS = (
    "name: V\nlevels:\n  - in: [ty]\nfilters:\n  - {property: etat, type: ty, display: tags}\n"
)


def _seed_tags(test_schema_url: str) -> None:
    """Propriété `etat` (ok / ko) sur le type `ty` : un filtre à tags possible."""

    async def _run() -> None:
        conn = await asyncpg.connect(test_schema_url)
        try:
            pd = await conn.fetchval(
                "INSERT INTO properties_defs (slug, label, functional_type_ref, type)"
                " SELECT 'etat', 'État', ft.id, 'restricted_list' FROM functional_type ft"
                " JOIN workspace w ON w.workspace_technical_key = ft.workspace_technical_key"
                " WHERE w.slug = $1 AND ft.slug = 'ty' RETURNING id",
                _WS,
            )
            for pos, slug in enumerate(("ok", "ko")):
                await conn.execute(
                    "INSERT INTO properties_allowed_values"
                    " (property_def_ref, slug, label, position) VALUES ($1, $2, $2, $3)",
                    pd,
                    slug,
                    pos,
                )
        finally:
            await conn.close()

    asyncio.run(_run())


def test_action_en_masse_droits_et_corps(
    monkeypatch: pytest.MonkeyPatch, test_schema_url: str, clean_admin_users: None
) -> None:
    """`…/bulk-set` : authentification, appartenance, corps strict ; une écriture."""
    with _client(monkeypatch, test_schema_url) as client:
        admin, user = _setup(client, test_schema_url)
        _seed_tags(test_schema_url)
        vid = client.post(
            _base(), json={"title": "V", "content": _WITH_TAGS}, cookies=admin
        ).json()["id"]
        doc = client.post(
            f"/api/workspaces/{_WS}/blocks/{_BLK}/documents",
            json={"title": "D", "slug": "doc-d", "functional_type_slug": "ty"},
            cookies=admin,
        )
        assert doc.status_code == 201, doc.text
        did = doc.json()["doc_technical_key"]
        url = f"{_base()}/{vid}/bulk-set"
        body = {"filter_index": 0, "value": "ok", "document_ids": [did]}
        assert client.post(url, json=body).status_code == 401
        assert client.post(url, json=body, cookies=user).status_code == 404  # non membre
        for bad in (
            {**body, "inconnu": 1},  # clé inconnue refusée, jamais ignorée
            {**body, "value": "Pas Un Slug"},
            {**body, "filter_index": -1},
            {**body, "document_ids": ["pas-un-uuid"]},
        ):
            assert client.post(url, json=bad, cookies=admin).status_code == 422, bad
        r = client.post(url, json=body, cookies=admin)
        assert r.status_code == 200, r.text
        assert r.json() == {"changed": 1, "unchanged": 0, "skipped": 0, "hidden": 0}


def test_action_en_masse_par_cle_api(
    monkeypatch: pytest.MonkeyPatch, test_schema_url: str, clean_admin_users: None
) -> None:
    """Une clé en lecture seule ne peut pas lancer l'action ; une clé en écriture le peut."""
    with _client(monkeypatch, test_schema_url) as client:
        admin, user = _setup(client, test_schema_url)
        _seed_tags(test_schema_url)

        async def _member() -> None:
            conn = await asyncpg.connect(test_schema_url)
            try:
                await conn.execute(
                    "INSERT INTO workspace_member (workspace_technical_key, user_id)"
                    " SELECT w.workspace_technical_key, u.id FROM workspace w, app_user u"
                    " WHERE w.slug = $1 AND u.email = $2",
                    _WS,
                    _USER,
                )
            finally:
                await conn.close()

        asyncio.run(_member())
        vid = client.post(
            _base(), json={"title": "V", "content": _WITH_TAGS}, cookies=admin
        ).json()["id"]
        url = f"{_base()}/{vid}/bulk-set"
        body = {"filter_index": 0, "value": "ok", "document_ids": []}
        for read_only, expected in ((True, 403), (False, 200)):
            pid = client.post(
                "/api/user/api-profiles", json={"name": f"lv-{read_only}"}, cookies=user
            ).json()["id"]
            scope = {"workspace_slug": _WS, "block_slug": None, "read_only": read_only}
            r = client.put(
                f"/api/user/api-profiles/{pid}/scopes", json={"scopes": [scope]}, cookies=user
            )
            assert r.status_code == 200, r.text
            raw = client.post(
                "/api/user/api-keys", json={"profile_id": pid, "label": "lv"}, cookies=user
            ).json()["key"]
            r = client.post(url, json=body, headers={"Authorization": f"Bearer {raw}"})
            assert r.status_code == expected, (read_only, r.text)
