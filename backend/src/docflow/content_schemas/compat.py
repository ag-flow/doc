"""Rétro-compatibilité à l'évolution d'un content schema (F11 — Task 5).

Faire évoluer un schéma ne doit pas invalider d'un coup les documents déjà
écrits. `check_retro_compat` compare l'ancien schéma au nouveau et énumère les
évolutions CASSANTES — celles qui rendraient un document valide hier invalide
aujourd'hui. Branché dans `store.upsert_schema`, une cassure est refusée en 409.

Décisions tranchées (le ticket laissait le détail ouvert) :

- ajouter un champ **requis sans défaut** casse (les vieux documents ne l'ont
  pas) ; ajouter un champ **optionnel**, ou **requis mais à défaut servi**, ne
  casse pas ;
- **changer le type** d'un champ casse (on n'essaie pas de distinguer un
  élargissement, inexprimable dans le sous-ensemble) ;
- **retirer une valeur d'`enum`** casse (une valeur écrite hier sort du
  vocabulaire) ; en ajouter ne casse pas ;
- **changer la nature** d'un champ (scalaire ↔ objet ↔ array) casse.
"""

from __future__ import annotations

from typing import Any

from docflow.codecs.base import CodecError


def _err(path: str, message: str, code: str) -> CodecError:
    return CodecError(path=path, message=message, code=code)


def _kind(node: dict[str, Any]) -> str:
    """Nature d'un nœud : objet, array ou scalaire — indépendamment du type exact."""
    if node.get("type") == "object" or "properties" in node:
        return "object"
    if node.get("type") == "array" or "items" in node:
        return "array"
    return "scalar"


def check_retro_compat(old: dict[str, Any], new: dict[str, Any]) -> list[CodecError]:
    """Évolutions cassantes de `old` vers `new`. Liste vide = évolution sûre."""
    errors: list[CodecError] = []
    _compare(old, new, path="", errors=errors)
    return errors


def _compare(
    old: dict[str, Any], new: dict[str, Any], *, path: str, errors: list[CodecError]
) -> None:
    _check_required_added(old, new, path=path, errors=errors)
    _check_type_change(old, new, path=path, errors=errors)
    _check_nesting_change(old, new, path=path, errors=errors)
    _check_enum_removed(old, new, path=path, errors=errors)
    _recurse(old, new, path=path, errors=errors)


def _check_required_added(
    old: dict[str, Any], new: dict[str, Any], *, path: str, errors: list[CodecError]
) -> None:
    old_req = {r for r in old.get("required", []) if isinstance(r, str)}
    new_props = new.get("properties", {})
    for name in new.get("required", []):
        if not isinstance(name, str) or name in old_req:
            continue
        child = new_props.get(name, {}) if isinstance(new_props, dict) else {}
        if not (isinstance(child, dict) and "default" in child):
            field_path = f"{path}.{name}" if path else name
            errors.append(
                _err(
                    field_path,
                    f"`{name}` devient obligatoire sans défaut (cassant pour l'existant).",
                    "breaking_required_added",
                )
            )


def _check_type_change(
    old: dict[str, Any], new: dict[str, Any], *, path: str, errors: list[CodecError]
) -> None:
    ot, nt = old.get("type"), new.get("type")
    if isinstance(ot, str) and isinstance(nt, str) and ot != nt:
        errors.append(
            _err(path or "<racine>", f"type modifié : {ot} → {nt}.", "breaking_type_narrowed")
        )


def _check_nesting_change(
    old: dict[str, Any], new: dict[str, Any], *, path: str, errors: list[CodecError]
) -> None:
    if _kind(old) != _kind(new):
        errors.append(
            _err(
                path or "<racine>",
                f"nature modifiée : {_kind(old)} → {_kind(new)}.",
                "breaking_nesting_changed",
            )
        )


def _check_enum_removed(
    old: dict[str, Any], new: dict[str, Any], *, path: str, errors: list[CodecError]
) -> None:
    oe, ne = old.get("enum"), new.get("enum")
    if isinstance(oe, list) and isinstance(ne, list):
        removed = [v for v in oe if v not in ne]
        if removed:
            errors.append(
                _err(
                    path or "<racine>",
                    f"valeurs retirées de l'énumération : {removed}.",
                    "breaking_enum_removed",
                )
            )


def _recurse(
    old: dict[str, Any], new: dict[str, Any], *, path: str, errors: list[CodecError]
) -> None:
    op, np_ = old.get("properties"), new.get("properties")
    if isinstance(op, dict) and isinstance(np_, dict):
        for name in op.keys() & np_.keys():
            if isinstance(op[name], dict) and isinstance(np_[name], dict):
                child_path = f"{path}.{name}" if path else name
                _compare(op[name], np_[name], path=child_path, errors=errors)
    oi, ni = old.get("items"), new.get("items")
    if isinstance(oi, dict) and isinstance(ni, dict):
        _compare(oi, ni, path=f"{path}.items" if path else "items", errors=errors)
