"""Base URL publique de l'instance quand `public_base_url` n'est pas configurée.

Deux besoins, deux sources. Les confondre faisait envoyer `http://localhost:8080`
aux destinataires des automates : le healthcheck du conteneur, requête locale
toutes les 30 s, remplaçait l'adresse publique retenue (bug 8e223a14).

- **Dans une requête** (contrat OpenAPI, métadonnées OAuth, retour Harpocrate) :
  la base de CETTE requête, telle que l'appelant nous joint. Elle vit dans une
  variable de contexte et ne déborde jamais sur une autre requête.
- **Hors requête** (worker d'automates, liens `{doc_url}` envoyés au dehors) :
  la dernière base PUBLIQUE vue, c'est-à-dire une requête passée par le proxy
  (`X-Forwarded-Host`), hors adresse locale et hors origine de preview.

`public_base_url`, quand elle est renseignée, prime toujours : c'est le réglage
fiable d'une instance, le reste n'est qu'un repli.
"""

from __future__ import annotations

import ipaddress
from collections.abc import Mapping
from contextvars import ContextVar, Token
from urllib.parse import urlsplit

import structlog

log = structlog.get_logger(__name__)

_request_base_url: ContextVar[str | None] = ContextVar("request_base_url", default=None)
_public_base_url: str | None = None


def configured_base_url(settings: object) -> str | None:
    """`public_base_url` de la configuration, sans barre oblique finale."""
    configured = getattr(settings, "public_base_url", None)
    return str(configured).rstrip("/") if configured else None


def effective_base_url(settings: object) -> str | None:
    """Configurée, sinon celle de la requête courante, sinon la dernière publique vue."""
    return configured_base_url(settings) or _request_base_url.get() or _public_base_url


def observe_request(headers: Mapping[str, str], scheme: str, settings: object) -> Token[str | None]:
    """Pose la base de la requête courante et retient celle qui est publique.

    Rend le jeton à passer à `end_request` une fois la requête servie.
    """
    global _public_base_url
    base = _request_base(headers, scheme)
    if base and base != _public_base_url and _is_public(headers, settings):
        log.warning(
            "public_base_url_derived",
            previous=_public_base_url,
            current=base,
            hint="PUBLIC_BASE_URL absent : les liens des automates suivent cette adresse",
        )
        _public_base_url = base
    return _request_base_url.set(base)


def end_request(token: Token[str | None]) -> None:
    _request_base_url.reset(token)


def _first(value: str) -> str:
    """Premier élément d'un en-tête proxy chaîné (`a, b` → `a`)."""
    return value.split(",")[0].strip()


def _request_base(headers: Mapping[str, str], scheme: str) -> str | None:
    host = headers.get("x-forwarded-host") or headers.get("host")
    if not host:
        return None
    proto = headers.get("x-forwarded-proto") or scheme
    return f"{_first(proto)}://{_first(host)}"


def _is_public(headers: Mapping[str, str], settings: object) -> bool:
    """La requête dit-elle l'adresse publique de l'application ?

    Seule une requête passée par le proxy le dit. Une adresse locale ne l'est
    jamais, même relayée. L'origine de preview non plus : elle sert du HTML non
    fiable, ce n'est pas l'adresse où l'on consulte un document.
    """
    forwarded = headers.get("x-forwarded-host")
    if not forwarded:
        return False
    host = _first(forwarded).lower()
    name = _hostname(host)
    if not name or _is_local(name):
        return False
    preview = getattr(settings, "preview_base_url", None)
    return not (preview and urlsplit(str(preview)).netloc.lower() == host)


def _hostname(host: str) -> str | None:
    """Nom d'hôte d'un en-tête `Host`, ou None s'il est malformé.

    L'en-tête vient de l'appelant : une valeur illisible (`[bad`) dit seulement
    qu'elle n'est pas une adresse publique, elle ne doit pas faire échouer la
    requête.
    """
    try:
        return urlsplit(f"//{host}").hostname
    except ValueError:
        return None


def _is_local(name: str) -> bool:
    if name == "localhost" or name.endswith(".localhost"):
        return True
    try:
        return ipaddress.ip_address(name).is_loopback
    except ValueError:
        return False
