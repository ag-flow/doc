"""Validation de STRUCTURE d'une vue de liste (épic Vues de liste, T1).

Ne vérifie que la forme — jamais l'existence des types/propriétés cités (c'est le
rôle de `documents.list_view_validation`, qui a la connexion). Principe repris de
`table_schema/validate` : toutes les erreurs d'un coup, chacune avec un chemin et
un code stable, pour une correction en une passe.
"""

from __future__ import annotations

from typing import Any

from docflow.codecs.base import CodecError
from docflow.codecs.list_view import grammar


def _err(path: str, message: str, code: str, allowed: tuple[str, ...] = ()) -> CodecError:
    return CodecError(
        path=path, message=message, code=code, allowed=allowed, doc=grammar.GRAMMAR_DOC
    )


def _is_slug(value: Any) -> bool:
    return isinstance(value, str) and bool(grammar.SLUG_RE.match(value))


def _check_name(view: dict[str, Any], errors: list[CodecError]) -> None:
    name = view.get("name")
    if not isinstance(name, str) or not name.strip():
        errors.append(_err("name", "`name` est obligatoire (chaîne non vide).", "missing_name"))


def _check_levels(view: dict[str, Any], errors: list[CodecError]) -> None:
    raw = view.get("levels")
    if raw is None:
        errors.append(
            _err("levels", "`levels` est obligatoire : au moins un niveau.", "missing_levels")
        )
        return
    if not isinstance(raw, list) or not raw:
        errors.append(_err("levels", "`levels` doit être une liste non vide.", "invalid_levels"))
        return
    for i, level in enumerate(raw):
        path = f"levels[{i}]"
        if not isinstance(level, dict):
            errors.append(_err(path, "un niveau doit être un objet.", "invalid_level"))
            continue
        if "in" in level:
            _check_slug_list(level["in"], f"{path}.in", "invalid_in", errors)


def _check_slug_list(value: Any, path: str, code: str, errors: list[CodecError]) -> None:
    """`value` doit être une liste de slugs ; sinon une erreur `code` sur `path`."""
    if not isinstance(value, list) or not all(_is_slug(v) for v in value):
        errors.append(_err(path, "attendu : une liste de slugs.", code))


def _check_columns(view: dict[str, Any], errors: list[CodecError]) -> None:
    raw = view.get("columns")
    if raw is None:
        return
    if not isinstance(raw, dict):
        errors.append(
            _err(
                "columns",
                "`columns` doit associer un type à une liste de propriétés.",
                "invalid_columns",
            )
        )
        return
    for type_slug, props in raw.items():
        if not _is_slug(type_slug):
            errors.append(_err(f"columns.{type_slug}", "clé de type invalide.", "invalid_columns"))
            continue
        _check_slug_list(props, f"columns.{type_slug}", "invalid_columns", errors)


def _check_filters(view: dict[str, Any], errors: list[CodecError]) -> None:
    raw = view.get("filters")
    if raw is None:
        return
    if not isinstance(raw, list):
        errors.append(_err("filters", "`filters` doit être une liste.", "invalid_filter"))
        return
    for i, flt in enumerate(raw):
        path = f"filters[{i}]"
        if not isinstance(flt, dict):
            errors.append(_err(path, "un filtre doit être un objet.", "invalid_filter"))
            continue
        if not _is_slug(flt.get("property")):
            errors.append(
                _err(f"{path}.property", "`property` (slug) est obligatoire.", "invalid_filter")
            )
        if not _is_slug(flt.get("type")):
            errors.append(_err(f"{path}.type", "`type` (slug) est obligatoire.", "invalid_filter"))
        display = flt.get("display")
        if display not in grammar.FILTER_DISPLAYS:
            errors.append(
                _err(
                    f"{path}.display",
                    f"affichage de filtre inconnu : {display!r}.",
                    "unknown_filter_display",
                    grammar.FILTER_DISPLAYS,
                )
            )


def validate_structure(view: Any) -> list[CodecError]:
    """Toutes les erreurs de forme de la vue. Liste vide = structure valide."""
    if view is None:
        return [_err("", "le document est vide.", "empty_content")]
    if not isinstance(view, dict):
        return [_err("", "une vue doit être un objet YAML.", "invalid_root")]
    errors: list[CodecError] = []
    _check_name(view, errors)
    _check_levels(view, errors)
    _check_columns(view, errors)
    _check_filters(view, errors)
    return errors
