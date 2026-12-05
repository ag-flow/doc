"""F11 — valideur d'instance et défauts servis à la lecture (Task 4)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import docflow.content_schemas as cs_pkg
from docflow.content_schemas import load_yaml_schema
from docflow.content_schemas.instance import apply_read_defaults, validate_instance

SEEDS = Path(cs_pkg.__file__).parent / "seeds"
MLD = load_yaml_schema((SEEDS / "table_schema.yaml").read_text())

_GOOD_DOC: dict[str, Any] = {
    "name": "users",
    "fields": [
        {"name": "id", "type": "uuid"},
        {"name": "email", "type": "string"},
    ],
    "docflow.relations": [
        {"name": "orders", "cardinality": "one-to-many"},
    ],
}

_SCHEMA_WITH_DEFAULT: dict[str, Any] = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "type": "object",
    "properties": {"flag": {"type": "boolean", "default": True}},
}


def test_valid_mld_instance_passes() -> None:
    assert validate_instance(MLD, _GOOD_DOC) == []


def test_missing_required_fails() -> None:
    no_name = {"fields": [{"name": "id", "type": "uuid"}]}
    assert any(e.code == "required_missing" for e in validate_instance(MLD, no_name))


def test_enum_violation_on_cardinality() -> None:
    doc = {
        "name": "t",
        "fields": [{"name": "id", "type": "uuid"}],
        "docflow.relations": [{"name": "r", "cardinality": "nope"}],
    }
    assert any(e.code == "enum_violation" for e in validate_instance(MLD, doc))


def test_type_mismatch() -> None:
    doc = {"name": "t", "fields": [{"name": 123, "type": "uuid"}]}
    assert any(e.code == "type_mismatch" for e in validate_instance(MLD, doc))


def test_unresolved_ref() -> None:
    schema = {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "type": "object",
        "properties": {"a": {"$ref": "#/$defs/missing"}},
    }
    assert any(e.code == "unresolved_ref" for e in validate_instance(schema, {"a": 1}))


def test_read_defaults_served_not_materialized() -> None:
    doc_without_field: dict[str, Any] = {}
    enriched = apply_read_defaults(_SCHEMA_WITH_DEFAULT, doc_without_field)
    assert enriched["flag"] is True  # servi à la lecture
    assert "flag" not in doc_without_field  # source non mutée
