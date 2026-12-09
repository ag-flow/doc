"""Contrat HTTP réel de la circulation des templates et de leurs vues (T5, lot 2).

Le corps multipart, les en-têtes de téléchargement, les codes d'erreur et
l'authentification, tels que l'interface (lot 3) les verra : par l'application
entière, pas par appel direct des fonctions de route.
"""

from __future__ import annotations

import io
import pathlib
import shutil
import zipfile

import pytest
import yaml
from fastapi.testclient import TestClient

import docflow.templates.router as tr
from docflow.app import app
from docflow.templates import catalog
from docflow.templates.archive import pack_bundle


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
    monkeypatch.setenv("JWT_SECRET", "test_jwt_tpl_files")
    return dest


def _login(client: TestClient) -> None:
    creds = {"username": "tplfiles", "password": "tplfiles_pw_123456"}
    client.post("/api/setup/init-admin", json={**creds, "email": "tplfiles@example.com"})
    assert client.post("/api/auth/login", json=creds).status_code == 200


def _zip_copy(lib: pathlib.Path, slug: str) -> bytes:
    raw = yaml.safe_load((lib / "vues-demo.yaml").read_text())
    raw["template"] = slug
    views = {p.stem: p.read_text() for p in (lib / "vues-demo.views").glob("*.yaml")}
    return pack_bundle(slug, yaml.safe_dump(raw, allow_unicode=True, sort_keys=False), views)


def test_routes_de_fichiers_fermees_sans_authentification(lib: pathlib.Path) -> None:
    with TestClient(app) as client:
        files = {"file": ("x.zip", _zip_copy(lib, "vues-http"), "application/zip")}
        assert client.post("/api/templates/upload", files=files).status_code == 401
        assert client.get("/api/templates/vues-demo/download").status_code == 401
        assert client.get("/api/templates/vues-demo/source").status_code == 401
        # Le listing annonce désormais les vues : fermé lui aussi (fail closed).
        assert client.get("/api/templates").status_code == 401
    assert not (lib / "vues-http.yaml").exists()


def test_circulation_de_bout_en_bout(lib: pathlib.Path) -> None:
    with TestClient(app) as client:
        _login(client)
        # Envoi multipart d'une archive : 201, TemplateInfo + list_views + warnings.
        files = {"file": ("vues-http.zip", _zip_copy(lib, "vues-http"), "application/zip")}
        r = client.post("/api/templates/upload", files=files)
        assert r.status_code == 201, r.text
        body = r.json()
        assert body["template"] == "vues-http"
        assert body["list_views"] == ["backlog", "documentation"]
        assert body["warnings"] == []
        listed = {t["template"]: t for t in client.get("/api/templates").json()}
        assert listed["vues-http"]["list_views"] == ["backlog", "documentation"]

        # Téléchargement : archive nommée d'après le slug.
        r = client.get("/api/templates/vues-http/download")
        assert r.status_code == 200
        assert r.headers["content-type"] == "application/zip"
        assert r.headers["content-disposition"] == 'attachment; filename="vues-http.zip"'
        names = sorted(zipfile.ZipFile(io.BytesIO(r.content)).namelist())
        assert names == [
            "vues-http.views/backlog.yaml",
            "vues-http.views/documentation.yaml",
            "vues-http.yaml",
        ]

        # Lecture : le texte brut reste du texte, la source JSON porte les vues.
        r = client.get("/api/templates/vues-http/yaml")
        assert r.headers["content-type"].startswith("text/plain")
        assert "list_views" in r.text
        source = client.get("/api/templates/vues-http/source").json()
        assert set(source) == {"template", "yaml_content", "views"}
        assert set(source["views"]) == {"backlog", "documentation"}

        # Mise à jour par l'enveloppe JSON : le dossier devient exactement `views`.
        raw = yaml.safe_load(source["yaml_content"])
        raw["list_views"] = ["backlog"]
        put = client.put(
            "/api/templates/vues-http/yaml",
            json={
                "yaml_content": yaml.safe_dump(raw, allow_unicode=True, sort_keys=False),
                "views": {"backlog": source["views"]["backlog"]},
            },
        )
        assert put.status_code == 200, put.text
        assert put.json()["list_views"] == ["backlog"]
        assert sorted(p.name for p in (lib / "vues-http.views").iterdir()) == ["backlog.yaml"]

        # Suppression : le YAML et le dossier de vues partent ensemble.
        assert client.delete("/api/templates/vues-http").status_code == 204
        assert not (lib / "vues-http.yaml").exists()
        assert not (lib / "vues-http.views").exists()
        client.cookies.clear()


def test_codes_d_erreur_de_l_envoi(lib: pathlib.Path) -> None:
    with TestClient(app) as client:
        _login(client)
        r = client.post("/api/templates/upload", files={"file": ("x.json", b"{}", "text/plain")})
        assert r.status_code == 415
        r = client.post(
            "/api/templates/upload", files={"file": ("x.zip", b"pas une archive", "x/y")}
        )
        assert r.status_code == 422 and "corrompue" in r.json()["detail"]["message"]
        conflict = {"file": ("v.zip", _zip_copy(lib, "vues-demo"), "application/zip")}
        assert client.post("/api/templates/upload", files=conflict).status_code == 409
        missing = client.post("/api/templates/upload")
        assert missing.status_code == 422  # champ `file` absent
        client.cookies.clear()
