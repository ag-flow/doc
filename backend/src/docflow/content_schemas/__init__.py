"""Content schemas (F11) — le schéma d'un type de contenu devient de la donnée.

Un *content schema* est un JSON Schema (draft 2020-12) écrit en YAML, borné à un
sous-ensemble vérifié mécaniquement (`subset`), stocké en base (`store`) et
rattaché à un type fonctionnel. Un codec de type de contenu (ex. `table-schema`)
cesse alors de porter sa grammaire en dur : il lit son schéma depuis le store.
"""

from __future__ import annotations

from docflow.content_schemas.model import PINNED_DRAFT, ContentSchema
from docflow.content_schemas.yaml_io import load_yaml_schema

__all__ = [
    "PINNED_DRAFT",
    "ContentSchema",
    "load_yaml_schema",
]
