"""Valideur d'INSTANCE et défauts servis à la lecture (F11 — Task 4).

`validate_instance` dit si le contenu d'un document respecte son content schema ;
`apply_read_defaults` sert à la LECTURE les valeurs par défaut sans jamais les
matérialiser dans la source — un vieux document se lit enrichi, mais son contenu
en base n'est pas réécrit (exigence de rétro-compatibilité F11).

Les deux parcourent le schéma borné du sous-ensemble (objets, array d'objets au
premier rang, scalaires typés, `enum`, `$ref` vers `$defs`). Les cycles de `$ref`
sont écartés à l'admission ; un garde `seen` protège tout de même la récursion.
"""

from __future__ import annotations

import copy
import re
from typing import Any

from docflow.codecs.base import CodecError

_DEFS_REF = re.compile(r"#/\$defs/(.+)")

#: Prédicats de type JSON. `bool` est exclu de integer/number : en Python
#: `True` est un `int`, mais un booléen n'est pas un entier au sens du schéma.
_TYPE_CHECKS = {
    "object": lambda v: isinstance(v, dict),
    "array": lambda v: isinstance(v, list),
    "string": lambda v: isinstance(v, str),
    "integer": lambda v: isinstance(v, int) and not isinstance(v, bool),
    "number": lambda v: isinstance(v, (int, float)) and not isinstance(v, bool),
    "boolean": lambda v: isinstance(v, bool),
    "null": lambda v: v is None,
}


def _err(path: str, message: str, code: str) -> CodecError:
    return CodecError(path=path, message=message, code=code)


def validate_instance(schema: dict[str, Any], instance: Any) -> list[CodecError]:
    """Toutes les erreurs du contenu contre son schéma. Liste vide = valide."""
    errors: list[CodecError] = []
    _validate_node(schema, instance, path="", root=schema, seen=(), errors=errors)
    return errors


def _validate_node(
    node: dict[str, Any],
    value: Any,
    *,
    path: str,
    root: dict[str, Any],
    seen: tuple[str, ...],
    errors: list[CodecError],
) -> None:
    ref = node.get("$ref")
    if isinstance(ref, str):
        _validate_ref(ref, value, path=path, root=root, seen=seen, errors=errors)
        return

    declared = node.get("type")
    if isinstance(declared, str) and declared in _TYPE_CHECKS:
        if not _TYPE_CHECKS[declared](value):
            errors.append(_err(path, f"type attendu : {declared}.", "type_mismatch"))
            return  # inutile de descendre dans une valeur du mauvais type

    enum = node.get("enum")
    if isinstance(enum, list) and value not in enum:
        errors.append(_err(path, f"valeur hors énumération : {value!r}.", "enum_violation"))

    if isinstance(value, dict):
        _validate_object(node, value, path=path, root=root, seen=seen, errors=errors)
    elif isinstance(value, list):
        _validate_array(node, value, path=path, root=root, seen=seen, errors=errors)


def _validate_object(
    node: dict[str, Any],
    value: dict[str, Any],
    *,
    path: str,
    root: dict[str, Any],
    seen: tuple[str, ...],
    errors: list[CodecError],
) -> None:
    for name in node.get("required", []):
        if isinstance(name, str) and name not in value:
            field_path = f"{path}.{name}" if path else name
            errors.append(_err(field_path, f"`{name}` est obligatoire.", "required_missing"))
    props = node.get("properties")
    if isinstance(props, dict):
        for name, child in props.items():
            if name in value and isinstance(child, dict):
                child_path = f"{path}.{name}" if path else name
                _validate_node(
                    child, value[name], path=child_path, root=root, seen=seen, errors=errors
                )


def _validate_array(
    node: dict[str, Any],
    value: list[Any],
    *,
    path: str,
    root: dict[str, Any],
    seen: tuple[str, ...],
    errors: list[CodecError],
) -> None:
    items = node.get("items")
    if not isinstance(items, dict):
        return
    for i, element in enumerate(value):
        _validate_node(items, element, path=f"{path}[{i}]", root=root, seen=seen, errors=errors)


def _validate_ref(
    ref: str,
    value: Any,
    *,
    path: str,
    root: dict[str, Any],
    seen: tuple[str, ...],
    errors: list[CodecError],
) -> None:
    match = _DEFS_REF.fullmatch(ref)
    target = root.get("$defs", {}).get(match.group(1)) if match else None
    if not isinstance(target, dict):
        errors.append(_err(path, f"référence non résolue : {ref}.", "unresolved_ref"))
        return
    if ref in seen:
        return  # cycle (écarté à l'admission) : on ne redescend pas
    _validate_node(target, value, path=path, root=root, seen=(*seen, ref), errors=errors)


def apply_read_defaults(schema: dict[str, Any], instance: Any) -> Any:
    """Copie de l'instance enrichie des `default` du schéma, SANS muter l'entrée.

    Sert la lecture : un document écrit avant l'ajout d'un champ optionnel se lit
    avec son défaut, mais sa source en base reste inchangée (jamais matérialisé).
    """
    enriched = copy.deepcopy(instance)
    _fill_defaults(schema, enriched, root=schema, seen=())
    return enriched


def _fill_defaults(
    node: dict[str, Any], value: Any, *, root: dict[str, Any], seen: tuple[str, ...]
) -> None:
    ref = node.get("$ref")
    if isinstance(ref, str):
        match = _DEFS_REF.fullmatch(ref)
        target = root.get("$defs", {}).get(match.group(1)) if match else None
        if isinstance(target, dict) and ref not in seen:
            _fill_defaults(target, value, root=root, seen=(*seen, ref))
        return

    if isinstance(value, dict):
        props = node.get("properties")
        if isinstance(props, dict):
            for name, child in props.items():
                if not isinstance(child, dict):
                    continue
                if name not in value and "default" in child:
                    value[name] = copy.deepcopy(child["default"])
                elif name in value:
                    _fill_defaults(child, value[name], root=root, seen=seen)
    elif isinstance(value, list):
        items = node.get("items")
        if isinstance(items, dict):
            for element in value:
                _fill_defaults(items, element, root=root, seen=seen)
