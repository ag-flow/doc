"""Génération du slug d'instance d'un document : dérivation + unicité fratrie.

Quand un document est créé sans slug explicite (ex. `sync_child_documents` pour
les instances capture), on dérive un slug du titre et on le rend UNIQUE au sein
de la fratrie (même parent, ou racine du workspace) par un suffixe incrémental
déterministe : `base`, `base-2`, `base-3`… Un slug explicite en collision garde
le rejet 409 (intention appelant) — cette logique ne s'applique qu'au cas auto.

La règle d'un slug de document (2–80 car., minuscules, chiffres, tirets,
commence/finit par un alphanumérique) vit ICI, une seule fois : le schéma des
documents, les vues de liste et les templates qui en déposent l'importent.
"""

from __future__ import annotations

import re
import unicodedata
import uuid
from collections.abc import Collection

import asyncpg

#: Règle d'un slug de document : 2–80 car., minuscules, chiffres et tirets,
#: alphanumérique aux deux bouts (pas de `_`, pas de tiret final).
DOCUMENT_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,78}[a-z0-9]$")
DOCUMENT_SLUG_MAX = 80
#: Base suffixable : laisse la place au suffixe « -NNN » dans la limite des 80.
SUFFIXABLE_BASE_MAX = 76


def validate_document_slug(
    value: str, field: str = "slug", *, max_length: int = DOCUMENT_SLUG_MAX
) -> str:
    """Valide un slug de document ; `ValueError` (lisible par pydantic) sinon.

    `max_length` resserre la borne pour un slug destiné à être suffixé."""
    if not DOCUMENT_SLUG_RE.match(value) or len(value) > max_length:
        raise ValueError(
            f"{field} invalide : {value!r} — minuscules, chiffres et tirets,"
            f" 2–{max_length} chars, commence et finit par un alphanumérique"
        )
    return value


def document_base_slug(title: str) -> str:
    """Titre → base de slug valide (minuscules, tirets), jamais vide (fallback).

    Replie les accents (Réunion → reunion) avant de nettoyer.
    """
    s = unicodedata.normalize("NFKD", title).encode("ascii", "ignore").decode("ascii")
    s = s.strip().lower()
    s = re.sub(r"[^a-z0-9\s-]", "", s)  # garde alphanum, espaces, tirets
    s = re.sub(r"\s+", "-", s)  # espaces → tirets
    s = re.sub(r"-+", "-", s).strip("-")  # collapse + trim des tirets
    s = s[:SUFFIXABLE_BASE_MAX].strip("-")
    return s if len(s) >= 2 else "doc"


async def next_free_child_suffix(
    conn: asyncpg.Connection,
    wk: uuid.UUID,
    parent_id: uuid.UUID | None,
    base: str,
    reserved: Collection[str] = (),
) -> int:
    """Suffixe libre pour `base` dans la fratrie : 0 (= `base`) ou le plus petit
    N≥2 tel que `base-N` soit libre. Portée : (workspace, parent) ou racine.

    `reserved` : slugs déjà promis par l'appelant mais pas encore écrits (un plan
    calculé à blanc, dont plusieurs dépôts se disputeraient la même base)."""
    if parent_id is None:
        rows = await conn.fetch(
            "SELECT slug FROM document "
            "WHERE workspace_technical_key = $1 AND parent IS NULL "
            "AND slug IS NOT NULL AND (slug = $2 OR slug LIKE $2 || '-%')",
            wk,
            base,
        )
    else:
        rows = await conn.fetch(
            "SELECT slug FROM document "
            "WHERE workspace_technical_key = $1 AND parent = $2 "
            "AND slug IS NOT NULL AND (slug = $3 OR slug LIKE $3 || '-%')",
            wk,
            parent_id,
            base,
        )
    used = {r["slug"] for r in rows} | set(reserved)
    if base not in used:
        return 0
    i = 2
    while f"{base}-{i}" in used:
        i += 1
    return i
