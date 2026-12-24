"""Base URL publique quand `public_base_url` n'est pas configurée (bug 8e223a14).

Le healthcheck du conteneur (`localhost:8080`, sans proxy) remplaçait l'adresse
publique retenue : les automates envoyaient `http://localhost:8080` au dehors.
Dans une requête, la base est celle de CETTE requête ; hors requête (worker),
c'est la dernière base PUBLIQUE vue, jamais une adresse locale.
"""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from docflow.app import app
from docflow.config import base_url

_PROXIED = {"x-forwarded-proto": "https", "x-forwarded-host": "doc.yoops.org", "host": "app:8080"}
_HEALTHCHECK = {"host": "localhost:8080"}


class _Configured:
    public_base_url = "https://cfg.example/"
    preview_base_url = None


class _Empty:
    public_base_url = None
    preview_base_url = "https://preview.yoops.org"


@pytest.fixture(autouse=True)
def _cold_start(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(base_url, "_public_base_url", None)


def _request(headers: dict[str, str], settings: object) -> Iterator[None]:
    token = base_url.observe_request(headers, "http", settings)
    try:
        yield
    finally:
        base_url.end_request(token)


def _seen(headers: dict[str, str], settings: object) -> None:
    for _ in _request(headers, settings):
        pass


def test_la_base_configuree_prime_toujours_et_sans_barre_finale() -> None:
    for _ in _request({"x-forwarded-host": "forge.example", "host": "x"}, _Configured()):
        assert base_url.effective_base_url(_Configured()) == "https://cfg.example"
    assert base_url.effective_base_url(_Configured()) == "https://cfg.example"


def test_hors_requete_la_derniere_base_publique_vue() -> None:
    _seen(_PROXIED, _Empty())
    assert base_url.effective_base_url(_Empty()) == "https://doc.yoops.org"


def test_le_healthcheck_local_ne_remplace_pas_la_base_publique() -> None:
    _seen(_PROXIED, _Empty())
    for _ in _request(_HEALTHCHECK, _Empty()):
        # Dans SA requête, l'appelant local reçoit sa propre base (dev local).
        assert base_url.effective_base_url(_Empty()) == "http://localhost:8080"
    assert base_url.effective_base_url(_Empty()) == "https://doc.yoops.org"


def test_demarrage_a_froid_aucune_adresse_locale_retenue() -> None:
    _seen(_HEALTHCHECK, _Empty())
    _seen({"x-forwarded-host": "127.0.0.1:8080"}, _Empty())
    _seen({"x-forwarded-host": "[::1]:8080"}, _Empty())
    _seen({"x-forwarded-host": "app.localhost"}, _Empty())
    assert base_url.effective_base_url(_Empty()) is None


def test_l_origine_de_preview_n_est_pas_l_adresse_de_l_application() -> None:
    _seen(_PROXIED, _Empty())
    _seen({"x-forwarded-proto": "https", "x-forwarded-host": "preview.yoops.org"}, _Empty())
    assert base_url.effective_base_url(_Empty()) == "https://doc.yoops.org"


def test_le_premier_hote_d_une_liste_x_forwarded_est_retenu() -> None:
    _seen({"x-forwarded-proto": "https, http", "x-forwarded-host": "doc.yoops.org, app"}, _Empty())
    assert base_url.effective_base_url(_Empty()) == "https://doc.yoops.org"


def test_le_middleware_retient_la_base_publique_et_ignore_le_healthcheck(
    monkeypatch: pytest.MonkeyPatch, test_schema_url: str
) -> None:
    monkeypatch.setenv("DATABASE_URL", test_schema_url)
    monkeypatch.setenv("JWT_SECRET", "test_jwt_base_url")
    monkeypatch.delenv("PUBLIC_BASE_URL", raising=False)
    with TestClient(app) as client:
        r = client.get("/api/schemas", headers=_PROXIED)
        assert r.status_code == 200
        assert client.get("/health", headers=_HEALTHCHECK).status_code == 200
        # Requête directe, sans proxy : ne dit rien de l'adresse publique.
        assert client.get("/health").status_code == 200
    assert base_url.effective_base_url(None) == "https://doc.yoops.org"


def test_le_contrat_openapi_d_un_appel_local_porte_sa_propre_base(
    monkeypatch: pytest.MonkeyPatch, test_schema_url: str
) -> None:
    monkeypatch.setenv("DATABASE_URL", test_schema_url)
    monkeypatch.setenv("JWT_SECRET", "test_jwt_base_url")
    monkeypatch.delenv("PUBLIC_BASE_URL", raising=False)
    with TestClient(app) as client:
        client.get("/api/schemas", headers=_PROXIED)
        r = client.get("/openapi.json", headers={"host": "localhost:8000"})
    assert r.json()["servers"][0]["url"] == "http://localhost:8000"
    # …sans rien changer pour le worker.
    assert base_url.effective_base_url(None) == "https://doc.yoops.org"


@pytest.mark.parametrize("forged", ["[bad", "doc.yoops.org:abc]", "[::1"])
def test_un_en_tete_proxy_malforme_ne_casse_pas_la_requete(forged: str) -> None:
    _seen(_PROXIED, _Empty())
    _seen({"x-forwarded-host": forged}, _Empty())
    assert base_url.effective_base_url(_Empty()) == "https://doc.yoops.org"
