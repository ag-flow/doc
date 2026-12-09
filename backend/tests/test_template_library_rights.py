"""La bibliothèque de templates et la galerie sont gérées par un admin (ticket 86c3367a).

La bibliothèque est commune à toute l'instance : un template installé est proposé
à l'import dans tous les workspaces. L'installer, le remplacer, le supprimer ou
consulter la galerie (qui fait télécharger au serveur une URL fournie par
l'appelant) exige le rôle admin, et pour une clé API un profil admin. Lire la
bibliothèque et importer dans un workspace accessible restent ouverts.
"""

from __future__ import annotations

import asyncio
import pathlib
import shutil

import asyncpg
import pytest
import yaml
from fastapi.testclient import TestClient

import docflow.templates.router as tr
from docflow.app import app
from docflow.templates import catalog
from docflow.templates.archive import pack_bundle

_ADMIN = "tplrights-admin@example.com"
_USER = "tplrights-user@example.com"
_PW = "tplrights_pw_123456"
_WS = "tplrights-ws"
_GALLERY = "https://gallery.example.com/templates"
# Sources de galerie de ce fichier : la table survit d'un test à l'autre.
_TEST_SOURCES = "https://%.example.com/%"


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
    monkeypatch.setenv("JWT_SECRET", "test_jwt_tpl_rights")
    return dest


def _login(client: TestClient, username: str) -> dict[str, str]:
    r = client.post("/api/auth/login", json={"username": username, "password": _PW})
    assert r.status_code == 200, r.text
    token = client.cookies.get("docflow_session")
    client.cookies.clear()  # jar propre : identité explicite à chaque requête
    assert token is not None
    return {"docflow_session": token}


def _sql(url: str, query: str, *args: object) -> None:
    async def _run() -> None:
        conn = await asyncpg.connect(url)
        try:
            await conn.execute(query, *args)
        finally:
            await conn.close()

    asyncio.run(_run())


def _setup(client: TestClient, url: str) -> tuple[dict[str, str], dict[str, str]]:
    """(cookies admin, cookies utilisateur validé non admin, membre de `_WS`)."""
    _sql(url, "DELETE FROM gallery_source WHERE url LIKE $1", _TEST_SOURCES)
    client.post(
        "/api/setup/init-admin",
        json={"username": "tplrightsadmin", "email": _ADMIN, "password": _PW},
    )
    admin = _login(client, "tplrightsadmin")
    r = client.post(
        "/api/admin/users",
        json={"email": _USER, "label": "Tpl Rights User", "password": _PW},
        cookies=admin,
    )
    assert r.status_code in (200, 201), r.text
    _sql(url, "UPDATE app_user SET validated = true, is_admin = false WHERE email = $1", _USER)
    r = client.post("/api/workspaces", json={"slug": _WS, "label": "Rights"}, cookies=admin)
    assert r.status_code == 201, r.text
    _sql(
        url,
        "INSERT INTO workspace_member (workspace_technical_key, user_id) "
        "SELECT w.workspace_technical_key, u.id FROM workspace w, app_user u "
        "WHERE w.slug = $1 AND u.email = $2",
        _WS,
        _USER,
    )
    return admin, _login(client, _USER.split("@")[0])


def _copy(lib: pathlib.Path, slug: str) -> tuple[str, dict[str, str]]:
    """Le template de test sous un autre slug : (YAML natif, vues)."""
    raw = yaml.safe_load((lib / "vues-demo.yaml").read_text())
    raw["template"] = slug
    views = {p.stem: p.read_text() for p in (lib / "vues-demo.views").glob("*.yaml")}
    return yaml.safe_dump(raw, allow_unicode=True, sort_keys=False), views


def _zip(lib: pathlib.Path, slug: str) -> dict[str, tuple[str, bytes, str]]:
    text, views = _copy(lib, slug)
    return {"file": (f"{slug}.zip", pack_bundle(slug, text, views), "application/zip")}


def _gallery_count(url: str) -> int:
    async def _run() -> int:
        conn = await asyncpg.connect(url)
        try:
            query = "SELECT count(*) FROM gallery_source WHERE url LIKE $1"
            return int(await conn.fetchval(query, _TEST_SOURCES))
        finally:
            await conn.close()

    return asyncio.run(_run())


def test_non_admin_ne_peut_ni_installer_ni_remplacer_ni_supprimer(
    lib: pathlib.Path, test_schema_url: str
) -> None:
    with TestClient(app) as client:
        _, user = _setup(client, test_schema_url)
        text, views = _copy(lib, "vues-user")
        original = (lib / "vues-demo.yaml").read_bytes()

        refused = [
            client.post(
                "/api/templates", json={"yaml_content": text, "views": views}, cookies=user
            ),
            client.post("/api/templates/upload", files=_zip(lib, "vues-user"), cookies=user),
            client.put(
                "/api/templates/vues-demo/yaml",
                json={"yaml_content": "template: vues-demo\n", "views": {}},
                cookies=user,
            ),
            client.delete("/api/templates/vues-demo", cookies=user),
            client.post(
                "/api/templates/gallery/pull",
                json={"source_url": _GALLERY, "template_slug": "vues-user"},
                cookies=user,
            ),
        ]

    assert [r.status_code for r in refused] == [403] * len(refused)
    assert not (lib / "vues-user.yaml").exists()
    assert not (lib / "vues-user.views").exists()
    assert (lib / "vues-demo.yaml").read_bytes() == original
    assert sorted(p.name for p in (lib / "vues-demo.views").iterdir()) == [
        "backlog.yaml",
        "documentation.yaml",
    ]


def test_non_admin_n_accede_pas_a_la_galerie(lib: pathlib.Path, test_schema_url: str) -> None:
    with TestClient(app) as client:
        admin, user = _setup(client, test_schema_url)
        made = client.post(
            "/api/templates/gallery/sources",
            json={"label": "Source admin", "url": _GALLERY},
            cookies=admin,
        )
        assert made.status_code == 201, made.text
        source_id = made.json()["id"]

        refused = [
            client.get("/api/templates/gallery/sources", cookies=user),
            client.post(
                "/api/templates/gallery/sources",
                json={"label": "Source user", "url": "https://other.example.com/"},
                cookies=user,
            ),
            client.delete(f"/api/templates/gallery/sources/{source_id}", cookies=user),
            client.get("/api/templates/gallery/config", cookies=user),
            # Ces deux-là feraient télécharger au serveur une URL de l'appelant.
            client.get("/api/templates/gallery", params={"source_url": _GALLERY}, cookies=user),
            client.post(
                "/api/templates/gallery/pull/diff",
                json={"source_url": _GALLERY, "template_slug": "vues-demo"},
                cookies=user,
            ),
        ]

    assert [r.status_code for r in refused] == [403] * len(refused)
    assert _gallery_count(test_schema_url) == 1  # rien ajouté, rien retiré


def test_admin_garde_la_main_sur_la_bibliotheque(lib: pathlib.Path, test_schema_url: str) -> None:
    with TestClient(app) as client:
        admin, _ = _setup(client, test_schema_url)
        text, views = _copy(lib, "vues-admin")
        r = client.post(
            "/api/templates", json={"yaml_content": text, "views": views}, cookies=admin
        )
        assert r.status_code == 201, r.text
        r = client.put(
            "/api/templates/vues-admin/yaml", json={"yaml_content": text}, cookies=admin
        )
        assert r.status_code == 200, r.text
        r = client.post("/api/templates/upload", files=_zip(lib, "vues-zip"), cookies=admin)
        assert r.status_code == 201, r.text
        assert client.delete("/api/templates/vues-admin", cookies=admin).status_code == 204

        sources = client.get("/api/templates/gallery/sources", cookies=admin)
        assert sources.status_code == 200, sources.text
        assert client.get("/api/templates/gallery/config", cookies=admin).status_code == 200
        made = client.post(
            "/api/templates/gallery/sources",
            json={"label": "Source", "url": _GALLERY},
            cookies=admin,
        )
        assert made.status_code == 201, made.text
        gone = client.delete(f"/api/templates/gallery/sources/{made.json()['id']}", cookies=admin)
        assert gone.status_code == 204

    assert not (lib / "vues-admin.yaml").exists()
    assert (lib / "vues-zip.yaml").exists()


def test_cle_api_d_un_admin_exige_un_profil_admin(
    lib: pathlib.Path, test_schema_url: str
) -> None:
    with TestClient(app) as client:
        admin, _ = _setup(client, test_schema_url)
        keys = {}
        for name, is_admin in (("tpl-normal", False), ("tpl-admin", True)):
            p = client.post(
                "/api/user/api-profiles", json={"name": name, "is_admin": is_admin}, cookies=admin
            )
            assert p.status_code == 201, p.text
            k = client.post(
                "/api/user/api-keys",
                json={"profile_id": p.json()["id"], "label": name},
                cookies=admin,
            )
            assert k.status_code == 201, k.text
            keys[name] = {"Authorization": f"Bearer {k.json()['key']}"}

        normal = client.post(
            "/api/templates/upload", files=_zip(lib, "vues-cle"), headers=keys["tpl-normal"]
        )
        assert normal.status_code == 403, normal.text
        assert not (lib / "vues-cle.yaml").exists()
        full = client.post(
            "/api/templates/upload", files=_zip(lib, "vues-cle"), headers=keys["tpl-admin"]
        )
        assert full.status_code == 201, full.text


def test_lecture_et_import_restent_ouverts_au_non_admin(
    lib: pathlib.Path, test_schema_url: str
) -> None:
    with TestClient(app) as client:
        _, user = _setup(client, test_schema_url)
        listed = client.get("/api/templates", cookies=user)
        assert listed.status_code == 200, listed.text
        assert "vues-demo" in {t["template"] for t in listed.json()}
        for path in ("yaml", "export", "download", "source"):
            r = client.get(f"/api/templates/vues-demo/{path}", cookies=user)
            assert r.status_code == 200, (path, r.text)
        imported = client.post(
            f"/api/workspaces/{_WS}/templates/import",
            json={"template": "vues-demo", "dry_run": True},
            cookies=user,
        )
        assert imported.status_code == 200, imported.text

        # Sans session : fermé, comme avant (fail closed).
        assert client.post("/api/templates/upload", files=_zip(lib, "x")).status_code == 401
        assert client.get("/api/templates/gallery/sources").status_code == 401
