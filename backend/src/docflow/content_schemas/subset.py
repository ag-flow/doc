"""Valideur d'ADMISSION d'un content schema (F11 — Task 2).

Un content schema n'est pas un JSON Schema quelconque : il est borné à un
sous-ensemble vérifié mécaniquement, pour que les deux valideurs (admission ici,
instance en `instance.py`) restent écrits à la main, sans dépendance, et que la
frontière reste lisible. `check_subset` dit si un schéma proposé y rentre.

Principe repris de `codecs/table_schema/validate` : **toutes les erreurs d'un
coup**, chacune avec son chemin et un code stable, pour une correction en une
passe.

Règles du sous-ensemble :

- draft **figé** à 2020-12 (`$schema` à l'URL exacte), jamais déduit ;
- mots-clés en **liste blanche** ; `oneOf`/`anyOf`/`allOf`/`if`/`then`/`else`
  sont refusés avec un code propre et le nom de la construction ;
- imbrication d'objets **≤ 1 niveau** : un objet imbriqué OU un array d'objets
  consomme l'unique niveau ; un array de scalaires ne compte pas ;
- pas de cycle de `$ref` entre définitions (y compris l'auto-référence directe).
"""

from __future__ import annotations

import re
from typing import Any

from docflow.codecs.base import CodecError

_DRAFT_2020_12_URL = "https://json-schema.org/draft/2020-12/schema"

#: Refusés explicitement : le message doit NOMMER la construction (ce sont les
#: branches conditionnelles/combinatoires qui feraient sortir du sous-ensemble).
_FORBIDDEN = ("oneOf", "anyOf", "allOf", "if", "then", "else")

#: Seuls mots-clés admis sur un nœud de schéma. Tout le reste → `unknown_keyword`.
#: `default` est admis : il porte la valeur servie à la lecture (cf. instance.py).
_ALLOWED_KEYWORDS = frozenset(
    {
        "$schema",
        "$defs",
        "$ref",
        "type",
        "title",
        "description",
        "properties",
        "items",
        "required",
        "enum",
        "default",
    }
)

#: Un seul niveau d'objet sous la racine (cf. Global Constraints F11).
_MAX_OBJECT_DEPTH = 1

_DEFS_REF = re.compile(r"#/\$defs/(.+)")


def _err(path: str, message: str, code: str) -> CodecError:
    return CodecError(path=path, message=message, code=code)


def check_subset(schema: dict[str, Any]) -> list[CodecError]:
    """Toutes les raisons pour lesquelles ce schéma sort du sous-ensemble.

    Liste vide = schéma admis.
    """
    errors: list[CodecError] = []
    if schema.get("$schema") != _DRAFT_2020_12_URL:
        errors.append(
            _err("", "`$schema` doit être figé au draft JSON Schema 2020-12.", "unpinned_draft")
        )
    _walk(schema, path="", obj_depth=0, at_root=True, errors=errors)
    _check_ref_cycles(schema, errors)
    return errors


def _walk(
    node: Any,
    *,
    path: str,
    obj_depth: int,
    at_root: bool,
    errors: list[CodecError],
) -> None:
    """Parcours récursif borné : mots-clés, constructions interdites, imbrication."""
    if not isinstance(node, dict):
        return

    depth = obj_depth
    is_object = node.get("type") == "object" or "properties" in node
    if is_object and not at_root:
        depth = obj_depth + 1
        if depth > _MAX_OBJECT_DEPTH:
            errors.append(
                _err(
                    path or "<racine>",
                    "imbrication d'objets trop profonde : un seul niveau est admis.",
                    "nesting_too_deep",
                )
            )

    for key in node:
        if key in _FORBIDDEN:
            errors.append(_err(path, f"construction interdite : « {key} ».", "forbidden_construct"))
        elif key not in _ALLOWED_KEYWORDS:
            errors.append(_err(path, f"mot-clé hors sous-ensemble : « {key} ».", "unknown_keyword"))

    props = node.get("properties")
    if isinstance(props, dict):
        for name, child in props.items():
            child_path = f"{path}.properties.{name}" if path else f"properties.{name}"
            _walk(child, path=child_path, obj_depth=depth, at_root=False, errors=errors)

    items = node.get("items")
    if isinstance(items, dict):
        _walk(
            items,
            path=f"{path}.items" if path else "items",
            obj_depth=depth,
            at_root=False,
            errors=errors,
        )

    defs = node.get("$defs")
    if isinstance(defs, dict):
        # Une définition réutilisable est vérifiée pour elle-même, à partir de son
        # propre niveau 0 : les cycles entre définitions sont traités à part.
        for name, child in defs.items():
            _walk(child, path=f"$defs.{name}", obj_depth=0, at_root=False, errors=errors)


def _check_ref_cycles(schema: dict[str, Any], errors: list[CodecError]) -> None:
    """Refuse tout cycle de `$ref` entre définitions, auto-référence comprise.

    Sans ce garde, un valideur d'instance suivant les `$ref` récurserait à
    l'infini sur `$defs/x → $defs/x`.
    """
    defs = schema.get("$defs")
    if not isinstance(defs, dict):
        return
    graph = {name: _defs_referenced(body) for name, body in defs.items()}

    grey: set[str] = set()
    done: set[str] = set()

    def has_cycle(name: str) -> bool:
        grey.add(name)
        for target in graph.get(name, set()):
            if target not in graph:
                continue  # $ref vers une définition absente : pas un cycle
            if target in grey or has_cycle(target):
                return True
        grey.discard(name)
        done.add(name)
        return False

    if any(has_cycle(n) for n in graph if n not in done):
        errors.append(_err("$defs", "référence circulaire entre définitions ($ref).", "ref_cycle"))


def _defs_referenced(node: Any) -> set[str]:
    """Noms de `$defs` cités par un `$ref` quelque part sous ce nœud."""
    found: set[str] = set()
    if isinstance(node, dict):
        ref = node.get("$ref")
        if isinstance(ref, str):
            match = _DEFS_REF.fullmatch(ref)
            if match:
                found.add(match.group(1))
        for value in node.values():
            found |= _defs_referenced(value)
    elif isinstance(node, list):
        for value in node:
            found |= _defs_referenced(value)
    return found
