"""Modèle d'un content schema (F11 — le schéma devient de la donnée).

Un content schema porte deux choses : le draft JSON Schema **figé** (jamais
déduit) et la racine du schéma. Le draft est contraint à `2020-12` ; tout autre
`$schema` est refusé à la construction plutôt que porté en base, où il
ouvrirait la porte à des mots-clés d'un autre draft.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from docflow.content_schemas.yaml_io import load_yaml_schema

#: Seul draft supporté, figé en colonne (cf. Global Constraints F11).
PINNED_DRAFT = "2020-12"
_DRAFT_2020_12_URL = "https://json-schema.org/draft/2020-12/schema"


@dataclass(frozen=True)
class ContentSchema:
    """Un JSON Schema borné : son draft figé et sa racine."""

    draft: str
    root: dict[str, Any]

    @classmethod
    def from_source(cls, source: str) -> ContentSchema:
        """Source YAML → ContentSchema. Lève `ValueError` si le draft n'est pas 2020-12."""
        root = load_yaml_schema(source)
        return cls(draft=_extract_draft(root), root=root)


def _extract_draft(root: dict[str, Any]) -> str:
    """Lit `$schema` et exige le draft 2020-12 — jamais de déduction."""
    declared = root.get("$schema")
    if not isinstance(declared, str):
        raise ValueError("`$schema` manquant : le draft JSON Schema doit être figé.")
    if declared != _DRAFT_2020_12_URL:
        raise ValueError(f"draft non supporté : {declared!r} (seul 2020-12 est admis).")
    return PINNED_DRAFT
