"""Adresse publique de l'instance : ce qui est réglé, sinon un repli.

Le repli a deux besoins, deux sources. Les confondre faisait envoyer `http://localhost:8080`
aux destinataires des automates : le healthcheck du conteneur, requête locale
toutes les 30 s, remplaçait l'adresse publique retenue (bug 8e223a14).

- **Dans une requête** (contrat OpenAPI, métadonnées OAuth, retour Harpocrate) :
  la base de CETTE requête, telle que l'appelant nous joint. Elle vit dans une
  variable de contexte et ne déborde jamais sur une autre requête.
- **Hors requête** (worker d'automates, liens `{doc_url}` envoyés au dehors) :
  la dernière base PUBLIQUE vue, c'est-à-dire une requête passée par le proxy
  (`X-Forwarded-Host`), hors adresse locale et hors origine de preview.

Une adresse RÉGLÉE prime toujours, dans cet ordre : `public_base_url` (variable
d'environnement), puis le réglage du superadmin dans l'interface
(`instance_settings/public_address.py`, qui en tient ici une copie en mémoire). Le reste
n'est qu'un repli, employé quand rien n'est réglé.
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
_interface_base_url: str | None = None


def configured_base_url(settings: object) -> str | None:
    """`public_base_url` de la configuration, sans barre oblique finale."""
    configured = getattr(settings, "public_base_url", None)
    return str(configured).rstrip("/") if configured else None


def set_interface_base_url(value: str | None) -> None:
    """Pose la copie en mémoire du réglage de l'interface (None = non réglée)."""
    global _interface_base_url
    _interface_base_url = value


def declared_base_url(settings: object) -> str | None:
    """Adresse RÉGLÉE par un humain (environnement, sinon interface), sans repli.

    Pour ce qui ne doit jamais suivre un en-tête de requête, comme les liens
    signés, qui portent un jeton.
    """
    return configured_base_url(settings) or _interface_base_url


def derived_base_url() -> str | None:
    """Dernière adresse publique vue par le proxy (repli, non garantie)."""
    return _public_base_url


def effective_base_url(settings: object) -> str | None:
    """Réglée, sinon celle de la requête courante, sinon la dernière publique vue."""
    return declared_base_url(settings) or _request_base_url.get() or _public_base_url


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
            hint="aucune adresse réglée : les liens des automates suivent celle-ci",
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
    if not name or is_local_host(name):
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


def is_local_host(name: str) -> bool:
    """`localhost` et ses sous-domaines, boucle locale, adresse non spécifiée."""
    if name == "localhost" or name.endswith(".localhost"):
        return True
    try:
        address = ipaddress.ip_address(name)
    except ValueError:
        return False
    # `::ffff:127.0.0.1` n'est pas `is_loopback` avant Python 3.13.
    address = getattr(address, "ipv4_mapped", None) or address
    return address.is_loopback or address.is_unspecified
