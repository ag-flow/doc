"""F11 — valideur d'admission : le schéma reste dans le sous-ensemble (Task 2)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import docflow.content_schemas as cs_pkg
from docflow.content_schemas import load_yaml_schema
from docflow.content_schemas.subset import check_subset

SEEDS = Path(cs_pkg.__file__).parent / "seeds"
DRAFT = "https://json-schema.org/draft/2020-12/schema"


def pinned(root: dict[str, Any]) -> dict[str, Any]:
    """Ajoute le `$schema` figé pour isoler le trait sous test de l'erreur de draft."""
    return {"$schema": DRAFT, **root}


def test_mld_schema_is_admitted() -> None:
    assert check_subset(load_yaml_schema((SEEDS / "table_schema.yaml").read_text())) == []


def test_oneof_rejected_and_named() -> None:
    errs = check_subset(pinned({"type": "object", "oneOf": [{"type": "string"}]}))
    assert any(e.code == "forbidden_construct" and "oneOf" in e.message for e in errs)


def test_nested_object_beyond_one_level_rejected() -> None:
    # objet -> array d'objets -> objet imbriqué = niveau 2
    schema = pinned(
        {
            "type": "object",
            "properties": {
                "rows": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "sub": {"type": "object", "properties": {"x": {"type": "string"}}}
                        },
                    },
                }
            },
        }
    )
    errs = check_subset(schema)
    assert any(e.code == "nesting_too_deep" for e in errs)


def test_array_of_scalars_is_not_a_level() -> None:
    schema = pinned(
        {"type": "object", "properties": {"tags": {"type": "array", "items": {"type": "string"}}}}
    )
    assert check_subset(schema) == []


def test_self_referential_ref_is_a_cycle() -> None:
    schema = pinned(
        {
            "type": "object",
            "$defs": {"x": {"$ref": "#/$defs/x"}},
            "properties": {"a": {"$ref": "#/$defs/x"}},
        }
    )
    errs = check_subset(schema)
    assert any(e.code == "ref_cycle" for e in errs)


def test_missing_draft_rejected() -> None:
    errs = check_subset({"type": "object"})  # pas de $schema
    assert any(e.code == "unpinned_draft" for e in errs)
