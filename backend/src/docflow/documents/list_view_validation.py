"""Validation d'une vue de liste contre le workspace (épic Vues de liste, T2).

La structure de la vue est contrôlée par le codec (`codecs.list_view.validate`),
sans accès au workspace. Ce module ajoute les **renvois croisés** : les types et
propriétés cités par la vue existent-ils vraiment, et conviennent-ils ? Il a la
connexion, donc s'appelle à la frontière d'écriture — même patron que
`content_validation.ensure_valid`.
"""

from __future__ import annotations

from typing import Any

from fastapi import HTTPException

from docflow.codecs.base import CodecError
from docflow.codecs.list_view import CONTENT_TYPE as _LIST_VIEW_TYPE
from docflow.codecs.list_view import grammar
from docflow.codecs.list_view.validate import validate_structure
from docflow.codecs.table_schema import yaml_io
from docflow.db.helpers import require_workspace

_SELECT_PROPS = """
SELECT ft.slug AS type_slug,
       pd.slug AS prop_slug,
       pd.type AS prop_type,
       EXISTS (
           SELECT 1 FROM properties_allowed_values av WHERE av.property_def_ref = pd.id
       ) AS has_values
FROM properties_defs pd
JOIN functional_type ft ON ft.id = pd.functional_type_ref
WHERE ft.workspace_technical_key = $1
"""


def _err(path: str, message: str, code: str, allowed: tuple[str, ...] = ()) -> CodecError:
    return CodecError(
        path=path, message=message, code=code, allowed=allowed, doc=grammar.GRAMMAR_DOC
    )


def _reject(errors: list[CodecError]) -> None:
    raise HTTPException(
        status_code=422,
        detail={
            "code": "list_view_invalid",
            "message": f"vue de liste invalide ({len(errors)} erreur(s))",
            "issues": [
                {
                    "path": e.path,
                    "code": e.code,
                    "message": e.message,
                    **({"allowed": list(e.allowed)} if e.allowed else {}),
                }
                for e in errors
            ],
        },
    )


async def ensure_list_view_valid_if_applicable(
    conn: Any, ws_slug: str, content_type: str | None, content: str | None
) -> None:
    """Valide une vue si le type de contenu est `list-view` ; sinon ne fait rien.

    Branché après `content_validation.ensure_valid` à chaque écriture générique
    (create/update/append) : éditer une vue par `update_document` la valide comme
    sa création.
    """
    if content_type == _LIST_VIEW_TYPE:
        await ensure_list_view_valid(conn, ws_slug, content)


async def ensure_list_view_valid(conn: Any, ws_slug: str, content: str | None) -> None:
    """Lève 422 si la vue est mal formée ou cite des types/propriétés invalides."""
    try:
        view = yaml_io.load(content)
    except yaml_io.YamlSyntaxError as exc:
        _reject([_err("", f"YAML illisible : {exc.detail}", "content_unparseable")])

    structure_errors = validate_structure(view)
    if structure_errors:
        _reject(structure_errors)

    wk = await require_workspace(conn, ws_slug)
    types, props = await load_schema(conn, wk)
    cross = check_cross_refs(view, types, props)
    if cross:
        _reject(cross)


#: {type: {propriété: (type de propriété, a des valeurs autorisées)}}
SchemaProps = dict[str, dict[str, tuple[str, bool]]]


async def load_schema(conn: Any, wk: Any) -> tuple[set[str], SchemaProps]:
    """(types connus, {type: {prop: (prop_type, a_des_valeurs)}}) du workspace.

    Public pour l'import de template (T5), qui valide ses vues contre ce schéma
    complété des types que le template apporte."""
    type_rows = await conn.fetch(
        "SELECT slug FROM functional_type WHERE workspace_technical_key = $1", wk
    )
    types = {r["slug"] for r in type_rows}
    props: dict[str, dict[str, tuple[str, bool]]] = {}
    for r in await conn.fetch(_SELECT_PROPS, wk):
        props.setdefault(r["type_slug"], {})[r["prop_slug"]] = (r["prop_type"], r["has_values"])
    return types, props


def check_cross_refs(view: dict[str, Any], types: set[str], props: SchemaProps) -> list[CodecError]:
    """Renvois de la vue (types, propriétés, filtres) absents ou inadaptés au schéma."""
    errors: list[CodecError] = []
    allowed_types = tuple(sorted(types))

    def _known_type(slug: Any, path: str) -> bool:
        if slug in types:
            return True
        errors.append(
            _err(path, f"type inconnu du workspace : « {slug} ».", "unknown_type", allowed_types)
        )
        return False

    for i, level in enumerate(view.get("levels", [])):
        if isinstance(level, dict):
            for slug in level.get("in", []) or []:
                _known_type(slug, f"levels[{i}].in")

    for type_slug, cols in (view.get("columns") or {}).items():
        if not _known_type(type_slug, f"columns.{type_slug}"):
            continue
        type_props = props.get(str(type_slug), {})
        known = tuple(sorted(type_props))
        for col in cols or []:
            if col not in type_props:
                errors.append(
                    _err(
                        f"columns.{type_slug}",
                        f"propriété inconnue du type : « {col} ».",
                        "unknown_property",
                        known,
                    )
                )

    for i, flt in enumerate(view.get("filters") or []):
        if not isinstance(flt, dict):
            continue
        type_slug, prop = flt.get("type"), flt.get("property")
        path = f"filters[{i}]"
        if not _known_type(type_slug, f"{path}.type"):
            continue
        type_props = props.get(str(type_slug), {})
        if prop not in type_props:
            errors.append(
                _err(
                    f"{path}.property",
                    f"propriété inconnue du type : « {prop} ».",
                    "unknown_property",
                    tuple(sorted(type_props)),
                )
            )
            continue
        prop_type, has_values = type_props[prop]
        if prop_type != "restricted_list" or not has_values:
            errors.append(
                _err(
                    f"{path}.property",
                    f"filtre « tags » : « {prop} » doit être une restricted_list à valeurs.",
                    "property_not_restricted",
                )
            )
    return errors
