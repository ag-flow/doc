"""Adresse publique réglée depuis l'interface : validation, stockage, propagation.

La valeur vit dans `instance_config` ; `config/base_url.py` en garde une copie en
mémoire, parce que ses lecteurs sont synchrones. Cette copie est mise à jour à
l'écriture, au démarrage et à chaque tick du worker d'automates : aucun
redémarrage n'est nécessaire, même si la base change hors de ce processus.
"""

from __future__ import annotations

import asyncio
import ipaddress
import re
import uuid
from urllib.parse import SplitResult, urlsplit

import asyncpg
import structlog

from docflow.config.base_url import is_local_host, set_interface_base_url

log = structlog.get_logger(__name__)

# 253 (nom d'hôte le plus long) + schéma et port.
_MAX_LENGTH = 270
_DEFAULT_PORTS = {"http": 80, "https": 443}
_LABEL = re.compile(r"[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?")
# Dernier label numérique (`127.1`, `2130706433`, `0x7f000001`) : un navigateur y
# lit une adresse IPv4 abrégée. Une vraie IPv4 est reconnue avant.
_NUMERIC_LABEL = re.compile(r"[0-9]+|0x[0-9a-f]*")

# Relecture et écriture ne se croisent pas : sans verrou, une relecture partie
# avant l'écriture remettrait en mémoire l'ancienne valeur.
_sync = asyncio.Lock()

_MESSAGES = {
    "empty": "Adresse vide.",
    "too_long": f"Adresse trop longue ({_MAX_LENGTH} caractères au plus).",
    "whitespace": "L'adresse ne doit contenir aucun espace.",
    "scheme": "L'adresse doit commencer par http:// ou https://.",
    "credentials": "L'adresse ne doit contenir ni identifiant ni mot de passe.",
    "extra_parts": "L'adresse s'arrête au nom d'hôte et au port : ni chemin, ni « ? », ni « # ».",
    "port": "Port invalide.",
    "host": "Nom d'hôte invalide (un nom accentué s'écrit sous sa forme « xn-- »).",
    "local": "Une adresse locale n'est pas joignable de l'extérieur.",
    "preview": "Cette adresse est l'origine de preview des maquettes, pas celle de docflow.",
}


class InvalidPublicAddress(ValueError):
    """Valeur refusée ; `code` nomme le motif pour l'interface."""

    def __init__(self, code: str) -> None:
        super().__init__(_MESSAGES[code])
        self.code = code


def normalize(raw: str, preview_base_url: str | None) -> str:
    """Origine canonique (schéma, hôte, port non standard), ou refus nommé."""
    _check_text(raw)
    parts = _split(raw)
    if parts.scheme not in _DEFAULT_PORTS:
        raise InvalidPublicAddress("scheme")
    if parts.path not in ("", "/") or "?" in raw or "#" in raw:
        raise InvalidPublicAddress("extra_parts")
    if "\\" in raw:
        raise InvalidPublicAddress("host")
    if "@" in parts.netloc:
        raise InvalidPublicAddress("credentials")
    authority = _authority(parts)
    if preview_base_url and authority == _authority(urlsplit(preview_base_url)):
        raise InvalidPublicAddress("preview")
    return f"{parts.scheme}://{authority}"


def _check_text(raw: str) -> None:
    if not raw:
        raise InvalidPublicAddress("empty")
    if len(raw) > _MAX_LENGTH:
        raise InvalidPublicAddress("too_long")
    # Avant `urlsplit`, qui retire en silence tabulations et retours à la ligne.
    if any(c.isspace() or not c.isprintable() for c in raw):
        raise InvalidPublicAddress("whitespace")


def _split(raw: str) -> SplitResult:
    try:
        return urlsplit(raw)
    except ValueError as exc:  # crochets IPv6 mal formés
        raise InvalidPublicAddress("host") from exc


def _authority(parts: SplitResult) -> str:
    """`hôte[:port]` en minuscules, sans le port par défaut du schéma."""
    host = _host(parts.hostname or "")
    try:
        port = parts.port
    except ValueError as exc:
        raise InvalidPublicAddress("port") from exc
    if port == 0:
        raise InvalidPublicAddress("port")
    return host if port in (None, _DEFAULT_PORTS.get(parts.scheme)) else f"{host}:{port}"


def _host(name: str) -> str:
    if is_local_host(name):
        raise InvalidPublicAddress("local")
    try:
        address = ipaddress.ip_address(name)
    except ValueError:
        labels = name.split(".")
        if not all(_LABEL.fullmatch(x) for x in labels) or _NUMERIC_LABEL.fullmatch(labels[-1]):
            raise InvalidPublicAddress("host") from None
        return name
    return f"[{address}]" if address.version == 6 else str(address)


async def reload(pool: asyncpg.Pool) -> str | None:
    """Relit la valeur stockée et la propage aux lecteurs synchrones."""
    async with _sync:
        stored: str | None = await pool.fetchval("SELECT public_base_url FROM instance_config")
        set_interface_base_url(stored)
        return stored


async def store(pool: asyncpg.Pool, url: str, *, author: uuid.UUID) -> None:
    """Enregistre une adresse déjà passée par `normalize`."""
    await _write(pool, url, author)


async def clear(pool: asyncpg.Pool, *, author: uuid.UUID) -> None:
    await _write(pool, None, author)


async def _write(pool: asyncpg.Pool, value: str | None, author: uuid.UUID) -> None:
    async with _sync:
        async with pool.acquire() as conn, conn.transaction():
            await conn.execute(
                "INSERT INTO instance_config (id) VALUES (true) ON CONFLICT (id) DO NOTHING"
            )
            previous: str | None = await conn.fetchval(
                "SELECT public_base_url FROM instance_config WHERE id FOR UPDATE"
            )
            if previous != value:
                await conn.execute(
                    "UPDATE instance_config SET public_base_url = $1, updated_at = now() WHERE id",
                    value,
                )
        set_interface_base_url(value)
    if previous != value:
        log.info("public_base_url_changed", user_id=str(author), previous=previous, current=value)
