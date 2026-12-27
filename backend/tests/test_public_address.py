"""Adresse publique réglée par le superadmin (ticket 5191e8a0).

Ordre : PUBLIC_BASE_URL > réglage de l'interface > repli (requête, puis dernière
adresse publique vue). Choisir cette adresse, c'est choisir où partent le retour
Vault, l'OAuth MCP et les liens signés : tout est réservé au superadmin, et la
valeur stockée ne vient jamais d'un en-tête.
"""

from __future__ import annotations

import asyncio
import json
import uuid
from collections.abc import AsyncIterator, Iterator
from typing import Any

import asyncpg
import pytest
from fastapi.testclient import TestClient
from structlog.testing import capture_logs

from docflow.app import app
from docflow.auth.password import hash_password
from docflow.automations import worker
from docflow.config import base_url
from docflow.instance_settings import public_address
from docflow.mcp import artifact_tools
from docflow.mcp.oauth import www_authenticate

_API = "/api/admin/public-address"
_ADDR = "https://doc.example"
_FORGED = {"x-forwarded-proto": "https", "x-forwarded-host": "forge.example", "host": "app:8080"}


class _NoEnv:
    public_base_url = None
    preview_base_url = "https://preview.example"


class _Env:
    public_base_url = "https://env.example/"
    preview_base_url = None


@pytest.fixture(autouse=True)
def _cold_start(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(base_url, "_public_base_url", None)
    monkeypatch.setattr(base_url, "_interface_base_url", None)


@pytest.fixture()
async def clean_config(db_pool: asyncpg.Pool) -> AsyncIterator[None]:
    await db_pool.execute("DELETE FROM instance_config")
    yield
    await db_pool.execute("DELETE FROM instance_config")


# ── Validation ───────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("raw", "code"),
    [
        ("", "empty"),
        ("doc.example", "scheme"),
        ("ftp://x", "scheme"),
        ("javascript:alert(1)", "scheme"),
        ("https://", "host"),
        ("https://x/chemin", "extra_parts"),
        ("https://x?a=1", "extra_parts"),
        ("https://x?", "extra_parts"),
        ("https://x#a", "extra_parts"),
        ("https://user@x", "credentials"),
        ("https://user:pw@x", "credentials"),
        ("https://x:abc", "port"),
        ("https://x:70000", "port"),
        ("https://x:0", "port"),
        ("https://exa_mple", "host"),
        ("https://-x.example", "host"),
        ("https://x\\@y", "host"),
        ("https://[bad", "host"),
        ("https://café.example", "host"),
        ("http://localhost:8080", "local"),
        ("http://LOCALHOST", "local"),
        ("http://app.localhost", "local"),
        ("http://127.0.0.1", "local"),
        ("http://127.1", "host"),
        ("http://2130706433", "host"),
        ("http://0x7f000001", "host"),
        ("http://0.0.0.0", "local"),
        ("http://[::1]", "local"),
        ("http://[::ffff:127.0.0.1]", "local"),
        ("https://preview.example", "preview"),
        ("https://PREVIEW.example:443/", "preview"),
        ("https://doc .example", "whitespace"),
        (" https://doc.example", "whitespace"),
        ("https://doc.exam\nple", "whitespace"),
        ("https://" + "a" * 400 + ".example", "too_long"),
    ],
)
def test_une_valeur_invalide_est_refusee_avec_son_motif(raw: str, code: str) -> None:
    with pytest.raises(public_address.InvalidPublicAddress) as exc:
        public_address.normalize(raw, "https://preview.example")
    assert exc.value.code == code


@pytest.mark.parametrize(
    ("raw", "stored"),
    [
        ("https://doc.example/", "https://doc.example"),
        ("HTTPS://Doc.Example", "https://doc.example"),
        ("https://doc.example:443", "https://doc.example"),
        ("http://doc.example:8080", "http://doc.example:8080"),
        ("http://192.168.1.10:8080", "http://192.168.1.10:8080"),
        ("https://xn--caf-dma.example", "https://xn--caf-dma.example"),
        ("https://[2001:db8::1]:8443", "https://[2001:db8::1]:8443"),
    ],
)
def test_une_valeur_valide_est_normalisee(raw: str, stored: str) -> None:
    assert public_address.normalize(raw, None) == stored


# ── Ordre de résolution et consommateurs ─────────────────────────────────────


async def _set(pool: asyncpg.Pool, url: str) -> None:
    await public_address.store(pool, url, author=uuid.uuid4())


async def test_la_valeur_d_interface_prime_sur_le_repli(
    db_pool: asyncpg.Pool, clean_config: None
) -> None:
    await _set(db_pool, _ADDR)
    token = base_url.observe_request(_FORGED, "http", _NoEnv())
    try:
        assert base_url.effective_base_url(_NoEnv()) == _ADDR
    finally:
        base_url.end_request(token)
    assert base_url.effective_base_url(_NoEnv()) == _ADDR


async def test_public_base_url_prime_partout(db_pool: asyncpg.Pool, clean_config: None) -> None:
    await _set(db_pool, _ADDR)
    assert base_url.effective_base_url(_Env()) == "https://env.example"
    assert base_url.declared_base_url(_Env()) == "https://env.example"


async def test_consommateurs_mcp(db_pool: asyncpg.Pool, clean_config: None) -> None:
    # Sans adresse réglée : comportement actuel conservé (lien relatif)…
    assert artifact_tools._upload_url(_NoEnv(), "u1") == "/api/uploads/u1"  # type: ignore[arg-type]
    # …même si une requête a une base propre : elle vient d'un en-tête.
    token = base_url.observe_request(_FORGED, "http", _NoEnv())
    assert artifact_tools._upload_url(_NoEnv(), "u1") == "/api/uploads/u1"  # type: ignore[arg-type]
    base_url.end_request(token)

    await _set(db_pool, _ADDR)
    assert artifact_tools._upload_url(_NoEnv(), "u1") == f"{_ADDR}/api/uploads/u1"  # type: ignore[arg-type]
    assert f'"{_ADDR}/.well-known/' in www_authenticate(_NoEnv())  # type: ignore[arg-type]


async def test_lien_signe_d_artefact(
    db_pool: asyncpg.Pool, clean_config: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    class _Secret:
        def reveal(self) -> str:
            return "s" * 32

    class _S(_NoEnv):
        artifact_link_ttl_seconds = 60
        jwt_secret = _Secret()

    async def _meta(*_: Any) -> None:
        return None

    monkeypatch.setattr(artifact_tools.service, "get_artifact_meta", _meta)
    await _set(db_pool, _ADDR)
    out = await artifact_tools.handle_get_artifact_link(
        db_pool,
        _S(),  # type: ignore[arg-type]
        {"workspace_slug": "ws", "artifact_id": str(uuid.uuid4())},
    )
    assert json.loads(out[0].text)["url"].startswith(f"{_ADDR}/api/")


async def test_le_worker_suit_un_changement_entre_deux_ticks(
    db_pool: asyncpg.Pool, clean_config: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[str | None] = []

    async def _purge(_: Any) -> None:
        seen.append(base_url.effective_base_url(_NoEnv()))

    monkeypatch.setattr(worker, "_purge_events", _purge)
    await _set(db_pool, _ADDR)
    await worker.tick(db_pool, _NoEnv())
    # Changement fait HORS de ce processus (restauration d'une sauvegarde).
    await db_pool.execute("UPDATE instance_config SET public_base_url = 'https://b.example'")
    await worker.tick(db_pool, _NoEnv())
    assert seen == [_ADDR, "https://b.example"]
    # Et un lien formé avec cette base n'a pas de double barre.
    assert (
        worker._doc_url(seen[1], uuid.UUID(int=1), "w", "b")
        == f"https://b.example/ws/w/blocs/b/documents/{uuid.UUID(int=1)}"
    )


async def test_une_valeur_effacee_rend_la_main_au_repli(
    db_pool: asyncpg.Pool, clean_config: None
) -> None:
    await _set(db_pool, _ADDR)
    await public_address.clear(db_pool, author=uuid.uuid4())
    assert base_url.effective_base_url(_NoEnv()) is None


async def test_chaque_changement_est_journalise_une_fois(
    db_pool: asyncpg.Pool, clean_config: None
) -> None:
    author = uuid.uuid4()
    with capture_logs() as journal:
        await public_address.clear(db_pool, author=author)  # rien à effacer
        await public_address.store(db_pool, _ADDR, author=author)
        await public_address.store(db_pool, _ADDR, author=author)  # identique
        await public_address.store(db_pool, "https://b.example", author=author)
        await public_address.clear(db_pool, author=author)
        await public_address.clear(db_pool, author=author)
    changes = [e for e in journal if e["event"] == "public_base_url_changed"]
    assert [(e["previous"], e["current"]) for e in changes] == [
        (None, _ADDR),
        (_ADDR, "https://b.example"),
        ("https://b.example", None),
    ]
    assert {e["user_id"] for e in changes} == {str(author)}


# ── API ──────────────────────────────────────────────────────────────────────


@pytest.fixture()
def client(
    monkeypatch: pytest.MonkeyPatch, test_schema_url: str, clean_admin_users: None
) -> Iterator[TestClient]:
    _sql(test_schema_url, "DELETE FROM instance_config")
    monkeypatch.setenv("DATABASE_URL", test_schema_url)
    monkeypatch.setenv("JWT_SECRET", "test_jwt_public_address_0123456789")
    monkeypatch.setenv("PREVIEW_BASE_URL", "https://preview.example")
    monkeypatch.delenv("PUBLIC_BASE_URL", raising=False)
    with TestClient(app) as c:
        yield c
    _sql(test_schema_url, "DELETE FROM instance_config")


def _sql(url: str, query: str, *args: Any) -> None:
    async def _do() -> None:
        conn = await asyncpg.connect(url)
        try:
            await conn.execute(query, *args)
        finally:
            await conn.close()

    asyncio.run(_do())


def _login(client: TestClient, username: str = "root") -> None:
    if username == "root":
        client.post(
            "/api/setup/init-admin",
            json={"username": "root", "email": "root@example.com", "password": "root_pw_123456"},
        )
    r = client.post("/api/auth/login", json={"username": username, "password": "root_pw_123456"})
    assert r.status_code == 200, r.text


def test_sans_authentification_401(client: TestClient) -> None:
    assert client.get(_API).status_code == 401
    assert client.put(_API, json={"public_base_url": _ADDR}).status_code == 401
    assert client.delete(_API).status_code == 401
    assert client.post(f"{_API}/check", json={"public_base_url": _ADDR}).status_code == 401


def test_un_non_superadmin_recoit_403(client: TestClient, test_schema_url: str) -> None:
    _login(client)
    _sql(
        test_schema_url,
        "INSERT INTO app_user (username, email, label, password_hash, is_admin, validated) "
        "VALUES ('bob', 'bob@example.com', 'Bob', $1, false, true)",
        hash_password("root_pw_123456"),
    )
    client.cookies.clear()
    _login(client, "bob")
    assert client.get(_API).status_code == 403
    assert client.put(_API, json={"public_base_url": _ADDR}).status_code == 403
    assert client.delete(_API).status_code == 403
    assert client.post(f"{_API}/check", json={"public_base_url": _ADDR}).status_code == 403


def test_une_cle_api_a_portee_limitee_ne_peut_pas_ecrire(client: TestClient) -> None:
    """Même portée par un superadmin : la clé n'a pas reçu ce droit."""
    _login(client)
    profile = client.post("/api/user/api-profiles", json={"name": "lecture", "is_admin": False})
    assert profile.status_code == 201, profile.text
    key = client.post(
        "/api/user/api-keys", json={"profile_id": profile.json()["id"], "label": "lecture"}
    )
    assert key.status_code == 201, key.text
    client.cookies.clear()
    hdrs = {"Authorization": f"Bearer {key.json()['key']}"}
    assert client.put(_API, json={"public_base_url": _ADDR}, headers=hdrs).status_code == 403
    assert client.delete(_API, headers=hdrs).status_code == 403


def test_regler_puis_effacer(client: TestClient) -> None:
    _login(client)
    assert client.get(_API).json() == {
        "effective_url": None,
        "origin": "none",
        "stored_url": None,
        "after_clear": {"url": None, "origin": "none"},
    }
    put = client.put(_API, json={"public_base_url": f"{_ADDR}/"})
    assert put.status_code == 200
    assert put.json()["effective_url"] == _ADDR
    assert put.json()["origin"] == "interface"
    assert put.json()["stored_url"] == _ADDR
    # Effet dès la requête suivante, en-tête forgé et requête locale compris.
    assert client.get("/health", headers={"host": "localhost:8080"}).status_code == 200
    servers = client.get("/openapi.json", headers=_FORGED).json()["servers"]
    assert servers == [{"url": _ADDR}]
    prm = client.get("/.well-known/oauth-protected-resource", headers=_FORGED).json()
    assert prm["resource"] == f"{_ADDR}/api/mcp"

    cleared = client.delete(_API)
    assert cleared.status_code == 200
    assert cleared.json()["origin"] == "none"
    assert client.get("/openapi.json", headers=_FORGED).json()["servers"] == [
        {"url": "https://forge.example"}
    ]


def test_le_retour_vault_suit_l_adresse_reglee(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from docflow.vault import router as vault_router

    seen: list[str] = []

    async def _start(*_: Any, redirect_uri: str, **__: Any) -> str:
        seen.append(redirect_uri)
        return "https://vault.example/go"

    monkeypatch.setattr(vault_router.vault_connect, "start_connect", _start)
    monkeypatch.setattr(vault_router, "_key", lambda _: "k")
    _login(client)
    client.put(_API, json={"public_base_url": _ADDR})
    r = client.post(
        "/api/admin/vault/connect/start",
        json={"name": "w", "url": "https://vault.example"},
        headers=_FORGED,
    )
    assert r.status_code == 200, r.text
    assert seen == [f"{_ADDR}/api/admin/vault/connect/callback"]


def test_l_adresse_deduite_est_annoncee_comme_telle(client: TestClient) -> None:
    _login(client)
    body = client.get(_API, headers=_FORGED).json()
    assert (body["effective_url"], body["origin"]) == ("https://forge.example", "derived")
    # La déduction n'est jamais enregistrée.
    assert body["stored_url"] is None


def test_refus_nomme_et_rien_n_est_ecrit(client: TestClient) -> None:
    _login(client)
    r = client.put(_API, json={"public_base_url": "http://localhost:8080"})
    assert r.status_code == 422
    assert r.json()["detail"]["code"] == "local"
    r = client.put(_API, json={"public_base_url": "https://preview.example"})
    assert r.json()["detail"]["code"] == "preview"
    assert client.put(_API, json={"public_base_url": _ADDR, "x": 1}).status_code == 422
    bad = client.post(f"{_API}/check", json={"public_base_url": "https://x/chemin"})
    assert (bad.status_code, bad.json()["detail"]["code"]) == (422, "extra_parts")
    # Un contrôle réussi rend la forme canonique et n'écrit rien non plus.
    ok = client.post(f"{_API}/check", json={"public_base_url": "HTTPS://Doc.Example/"})
    assert ok.json() == {"url": _ADDR}
    assert client.get(_API).json()["stored_url"] is None


def test_public_base_url_impose_refuse_l_ecriture_et_accepte_l_effacement(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    _login(client)
    client.put(_API, json={"public_base_url": _ADDR})
    monkeypatch.setattr(app.state.settings, "public_base_url", "https://env.example/")

    body = client.get(_API).json()
    assert (body["effective_url"], body["origin"]) == ("https://env.example", "env")
    assert body["stored_url"] == _ADDR
    assert body["after_clear"] == {"url": "https://env.example", "origin": "env"}

    r = client.put(_API, json={"public_base_url": "https://b.example"})
    assert r.status_code == 409
    assert r.json()["detail"]["code"] == "imposed_by_env"
    assert client.get(_API).json()["stored_url"] == _ADDR

    assert client.delete(_API).json()["stored_url"] is None


def test_la_valeur_survit_au_redemarrage(client: TestClient) -> None:
    _login(client)
    client.put(_API, json={"public_base_url": _ADDR})
    base_url.set_interface_base_url(None)  # mémoire d'un processus neuf
    with TestClient(app):
        assert base_url.effective_base_url(_NoEnv()) == _ADDR
