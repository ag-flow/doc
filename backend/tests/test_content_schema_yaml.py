"""F11 — chargement YAML d'un content schema et modèle ContentSchema (Task 1)."""

from __future__ import annotations

from pathlib import Path

import pytest

import docflow.content_schemas as cs_pkg
from docflow.content_schemas import ContentSchema, load_yaml_schema

SEEDS = Path(cs_pkg.__file__).parent / "seeds"


def test_load_mld_yaml_returns_object_root() -> None:
    src = (SEEDS / "table_schema.yaml").read_text()
    schema = load_yaml_schema(src)
    assert schema["type"] == "object"
    assert schema["properties"]["fields"]["type"] == "array"


def test_duplicate_key_is_rejected() -> None:
    with pytest.raises(ValueError):
        load_yaml_schema("type: object\ntype: array\n")


def test_content_schema_pins_draft() -> None:
    cs = ContentSchema.from_source((SEEDS / "table_schema.yaml").read_text())
    assert cs.draft == "2020-12"
