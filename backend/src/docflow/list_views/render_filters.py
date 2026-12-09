"""Filtres en tête d'une vue de liste : tags cliquables par type d'objet (épic Vues de liste, T3).

Un filtre de la vue vise UN type et une propriété `restricted_list` de ce type.
Ses tags sont les valeurs autorisées de cette propriété POUR CE TYPE (deux types
peuvent porter un `statut` aux valeurs différentes) — relues à chaque rendu.

Règles d'effet, toutes appliquées par le serveur :

- un filtre sans tag actif ne réduit rien ;
- plusieurs tags actifs d'un même filtre : l'objet a l'une des valeurs (OU) ;
- plusieurs filtres : chacun n'agit que sur les objets de son type ; deux filtres
  sur un même type se cumulent (ET) ;
- un objet d'un type qu'aucun filtre actif ne vise n'est jamais masqué.

La requête désigne les tags actifs par le rang du filtre dans la vue :
`f=<rang>:<valeur>,<valeur>` (paramètre répétable). Un rang ou une valeur
inconnus sont refusés (422) avec ce qui est admis : ils ne se devinent pas.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

import asyncpg
from fastapi import HTTPException

from docflow.documents.block_query import _Params
from docflow.list_views.render_schemas import ListViewFilter, ListViewFilterValue

_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9_-]*$")

_SELECT_FILTER_DEFS = """
SELECT ft.slug AS type_slug, ft.label AS type_label, pd.slug AS prop_slug, pd.label AS prop_label,
       pav.slug AS value_slug, pav.label AS value_label, pav.color
FROM functional_type ft
JOIN properties_defs pd ON pd.functional_type_ref = ft.id
LEFT JOIN properties_allowed_values pav ON pav.property_def_ref = pd.id
WHERE ft.workspace_technical_key = $1
  AND (ft.slug, pd.slug) IN (SELECT * FROM unnest($2::text[], $3::text[]))
ORDER BY ft.slug, pd.slug, pav.position, pav.created_at
"""


@dataclass(frozen=True)
class ActiveFilter:
    """Tags actifs d'un filtre : objets de `type_slug` gardés si `prop` ∈ `values`."""

    type_slug: str
    prop: str
    values: tuple[str, ...]


def _declared(view: dict[str, Any]) -> list[tuple[str, str]]:
    """(type, propriété) de chaque filtre de la vue, dans l'ordre déclaré."""
    return [(str(f["type"]), str(f["property"])) for f in view.get("filters") or []]


def parse_active(raw: list[str], view: dict[str, Any]) -> dict[int, tuple[str, ...]]:
    """`f=<rang>:<v1>,<v2>` → {rang: valeurs}. 422 si la forme ou le rang est faux.

    Les valeurs sont contrôlées contre les tags réels par `load_filters`."""
    declared = _declared(view)
    active: dict[int, tuple[str, ...]] = {}
    for item in raw:
        index_txt, sep, values_txt = item.partition(":")
        values = tuple(v for v in values_txt.split(",") if v)
        if not sep or not index_txt.isdigit() or not all(_SLUG_RE.match(v) for v in values):
            raise HTTPException(
                status_code=422,
                detail=f"filtre illisible : « {item} » ; forme attendue <rang>:<valeur>,<valeur>",
            )
        index = int(index_txt)
        if index >= len(declared):
            raise HTTPException(
                status_code=422,
                detail=f"filtre inconnu : rang {index} ; la vue en déclare {len(declared)}",
            )
        merged = active.get(index, ()) + values
        active[index] = tuple(dict.fromkeys(merged))  # sans doublon, ordre gardé
    return active


async def load_filters(
    conn: asyncpg.Connection,
    wk: object,
    view: dict[str, Any],
    active: dict[int, tuple[str, ...]],
) -> tuple[list[ListViewFilter], list[ActiveFilter]]:
    """(filtres affichés avec leurs tags, filtres à appliquer). 422 si un tag
    actif n'est pas une valeur de la propriété pour le type visé."""
    declared = _declared(view)
    if not declared:
        return [], []
    rows = await conn.fetch(
        _SELECT_FILTER_DEFS, wk, [t for t, _ in declared], [p for _, p in declared]
    )
    meta: dict[tuple[str, str], tuple[str, str]] = {}
    values: dict[tuple[str, str], list[ListViewFilterValue]] = {}
    for r in rows:
        key = (r["type_slug"], r["prop_slug"])
        meta[key] = (r["type_label"] or r["type_slug"], r["prop_label"])
        if r["value_slug"] is not None:
            values.setdefault(key, []).append(
                ListViewFilterValue(slug=r["value_slug"], label=r["value_label"], color=r["color"])
            )
    shown: list[ListViewFilter] = []
    applied: list[ActiveFilter] = []
    for index, key in enumerate(declared):
        tags = values.get(key, [])
        on = active.get(index, ())
        unknown = [v for v in on if v not in {t.slug for t in tags}]
        if unknown:
            raise HTTPException(
                status_code=422,
                detail=(
                    f"tag inconnu pour le filtre {index} ({key[0]}.{key[1]}) : "
                    f"{', '.join(unknown)} ; tags : {', '.join(t.slug for t in tags) or '(aucun)'}"
                ),
            )
        type_label, prop_label = meta.get(key, (key[0], key[1]))
        shown.append(
            ListViewFilter(
                index=index,
                type_slug=key[0],
                type_label=type_label,
                property=key[1],
                label=prop_label,
                values=tags,
                active=list(on),
            )
        )
        if on:
            applied.append(ActiveFilter(type_slug=key[0], prop=key[1], values=on))
    return shown, applied


def filter_predicate(p: _Params, filters: list[ActiveFilter]) -> str:
    """Condition SQL sur `d`/`ft` : vraie pour un objet que les filtres gardent.

    Un objet d'un autre type que celui d'un filtre passe ce filtre sans condition."""
    terms = []
    for f in filters:
        terms.append(
            f"(ft.slug IS DISTINCT FROM {p.add(f.type_slug)} OR EXISTS ("
            " SELECT 1 FROM properties_values fpv"
            " JOIN properties_defs fpd ON fpd.id = fpv.property_def_ref"
            " JOIN properties_value_version fpvv"
            "   ON fpvv.property_value_ref = fpv.id AND fpvv.version_number = fpv.version"
            " JOIN properties_allowed_values fpav ON fpav.id = fpvv.allowed_value_ref"
            f" WHERE fpv.document_ref = d.doc_technical_key AND fpd.slug = {p.add(f.prop)}"
            f" AND fpav.slug = ANY({p.add(list(f.values))}::text[])))"
        )
    return " AND ".join(terms) if terms else "true"
