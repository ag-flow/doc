"""F11 — rétro-compatibilité à l'évolution d'un content schema (Task 5)."""

from __future__ import annotations

from typing import Any

from docflow.content_schemas.compat import check_retro_compat

DRAFT = "https://json-schema.org/draft/2020-12/schema"

_BASE: dict[str, Any] = {
    "$schema": DRAFT,
    "type": "object",
    "required": ["name"],
    "properties": {"name": {"type": "string"}},
}


def _with(props: dict[str, Any], required: list[str] | None = None) -> dict[str, Any]:
    schema = {
        "$schema": DRAFT,
        "type": "object",
        "required": required if required is not None else ["name"],
        "properties": {"name": {"type": "string"}, **props},
    }
    return schema


def test_optional_field_with_default_is_compatible() -> None:
    new = _with({"flag": {"type": "boolean", "default": False}})
    assert check_retro_compat(_BASE, new) == []


def test_required_field_without_default_is_breaking() -> None:
    new = _with({"flag": {"type": "boolean"}}, required=["name", "flag"])
    assert any(e.code == "breaking_required_added" for e in check_retro_compat(_BASE, new))


def test_type_narrowing_is_breaking() -> None:
    new = _with({})
    new["properties"]["name"] = {"type": "integer"}  # string -> integer
    assert any(e.code == "breaking_type_narrowed" for e in check_retro_compat(_BASE, new))


def test_removing_enum_value_is_breaking() -> None:
    old = _with({"status": {"type": "string", "enum": ["a", "b", "c"]}})
    new = _with({"status": {"type": "string", "enum": ["a", "b"]}})
    assert any(e.code == "breaking_enum_removed" for e in check_retro_compat(old, new))


def test_nesting_change_is_breaking() -> None:
    old = _with({"rows": {"type": "array", "items": {"type": "string"}}})
    new = _with(
        {
            "rows": {
                "type": "array",
                "items": {"type": "object", "properties": {"x": {"type": "string"}}},
            }
        }
    )
    assert any(e.code == "breaking_nesting_changed" for e in check_retro_compat(old, new))
