"""SQL du rendu d'une vue de liste (épic Vues de liste, T2).

Tout est trié et paginé par le serveur : un tri fait sur la seule page chargée
donnerait un résultat faux (épic « Filtrer une liste sans perdre l'arborescence »).
SQL 100 % paramétré via `_Params` : un slug de type ou de propriété n'est jamais
interpolé dans la chaîne. Les seuls fragments assemblés (sens du tri, alias) sortent
de listes fermées.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass

from docflow.documents.block_query import _Params
from docflow.list_views.render_filters import ActiveFilter, filter_predicate
from docflow.list_views.render_schemas import TITLE_SORT

_COLUMNS = (
    "d.doc_technical_key AS id, d.title, ft.slug AS functional_type_slug, d.type,"
    " d.updated_at, d.updated_by"
)

# Clé de tri d'une propriété, une colonne par famille de type : une même colonne
# (même slug) peut porter des types différents selon le type d'objet. Chaque ligne
# n'en renseigne qu'une ; les lignes sans valeur ont les quatre à NULL et se
# regroupent en fin de liste (NULLS LAST), dans les deux sens.
_SORT_LATERAL = """
LEFT JOIN LATERAL (
    SELECT pav.position AS s_pos,
           CASE WHEN pd.type IN ('int', 'float') AND pg_input_is_valid(pvv.value, 'numeric')
                THEN pvv.value::numeric END AS s_num,
           CASE WHEN pd.type = 'date' AND pg_input_is_valid(pvv.value, 'date')
                THEN pvv.value::date END AS s_date,
           CASE WHEN pd.type NOT IN ('restricted_list', 'int', 'float', 'date')
                THEN pvv.value END AS s_txt
    FROM properties_values pv
    JOIN properties_defs pd ON pd.id = pv.property_def_ref
    JOIN properties_value_version pvv
        ON pvv.property_value_ref = pv.id AND pvv.version_number = pv.version
    LEFT JOIN properties_allowed_values pav ON pav.id = pvv.allowed_value_ref
    WHERE pv.document_ref = d.doc_technical_key AND pd.slug = {key}
    LIMIT 1
) s ON true"""


@dataclass(frozen=True)
class Sort:
    """Tri validé : `key` est `title` ou une colonne de la vue (liste blanche)."""

    key: str
    desc: bool


def _sort_parts(sort: Sort, p: _Params) -> tuple[str, str]:
    """(jointure de tri, termes ORDER BY). Le titre puis l'id départagent toujours."""
    direction = "DESC" if sort.desc else "ASC"
    if sort.key == TITLE_SORT:
        return "", f"d.title {direction}, d.doc_technical_key ASC"
    join = _SORT_LATERAL.format(key=p.add(sort.key))
    terms = ", ".join(
        f"s.{col} {direction} NULLS LAST" for col in ("s_pos", "s_num", "s_date", "s_txt")
    )
    return join, f"{terms}, d.title ASC, d.doc_technical_key ASC"


def _first_level_where(
    p: _Params,
    block_id: uuid.UUID,
    types_in: list[str] | None,
    roots_only: bool,
    filters: list[ActiveFilter],
) -> str:
    where = [f"d.data_block_ref = {p.add(block_id)}", "NOT d.is_list_view"]
    if types_in is not None:
        where.append(f"ft.slug = ANY({p.add(types_in)}::text[])")
    if roots_only:
        where.append("d.parent IS NULL")
    where.append(filter_predicate(p, filters))
    return " AND ".join(where)


def first_level_count(
    block_id: uuid.UUID,
    types_in: list[str] | None,
    roots_only: bool,
    filters: list[ActiveFilter],
) -> tuple[str, list[object]]:
    """Nombre d'objets du niveau 1 (filtres compris) : la base de la pagination."""
    p = _Params()
    where = _first_level_where(p, block_id, types_in, roots_only, filters)
    sql = (
        "SELECT count(*) FROM document d"
        " LEFT JOIN functional_type ft ON ft.id = d.functional_type_ref"
        f" WHERE {where}"
    )
    return sql, p.values


def first_level_ids(
    block_id: uuid.UUID,
    types_in: list[str] | None,
    roots_only: bool,
    filters: list[ActiveFilter],
) -> tuple[str, list[object]]:
    """Tout le niveau 1, sans page ni tri : ce que la vue affiche, pour l'action
    en masse (T4), qui ne modifie que des objets affichés."""
    p = _Params()
    where = _first_level_where(p, block_id, types_in, roots_only, filters)
    sql = (
        "SELECT d.doc_technical_key AS id FROM document d"
        " LEFT JOIN functional_type ft ON ft.id = d.functional_type_ref"
        f" WHERE {where}"
    )
    return sql, p.values


def first_level_page(
    block_id: uuid.UUID,
    types_in: list[str] | None,
    roots_only: bool,
    filters: list[ActiveFilter],
    sort: Sort,
    page: int,
    page_size: int,
) -> tuple[str, list[object]]:
    """Une page du niveau 1 : les objets des types cités, où qu'ils soient dans le
    bloc (épic D16) ; sans `IN`, tout le bloc — ou ses racines quand la vue a des
    niveaux suivants, pour qu'un objet n'y apparaisse pas deux fois. Un objet
    masqué par un filtre n'y est pas, ni donc ce qui en dépend."""
    p = _Params()
    where = _first_level_where(p, block_id, types_in, roots_only, filters)
    join, order = _sort_parts(sort, p)
    sql = (
        f"SELECT {_COLUMNS} FROM document d"
        f" LEFT JOIN functional_type ft ON ft.id = d.functional_type_ref{join}"
        f" WHERE {where} ORDER BY {order}"
        f" LIMIT {p.add(page_size)} OFFSET {p.add((page - 1) * page_size)}"
    )
    return sql, p.values


def next_level(
    block_id: uuid.UUID,
    parents: list[uuid.UUID],
    types_in: list[str] | None,
    filters: list[ActiveFilter],
    sort: Sort,
) -> tuple[str, list[object]]:
    """Le niveau suivant : pour chaque parent, ses descendants LES PLUS PROCHES des
    types cités (sans `IN` : ses enfants directs), triés à l'intérieur du parent.

    La descente s'arrête au premier objet retenu : ce qui est sous lui relève du
    niveau d'après. Elle ne traverse pas non plus un autre parent du même niveau,
    qui porte lui-même ses descendants : un objet n'apparaît qu'une fois par niveau.

    Les filtres s'appliquent aux objets retenus : un objet masqué disparaît avec ce
    qui dépend de lui, son parent reste affiché, même vide.
    """
    p = _Params()
    blk, par, tin = p.add(block_id), p.add(parents), p.add(types_in)
    hit = f"coalesce({tin}::text[] IS NULL OR ft.slug = ANY({tin}::text[]), false)"
    join, order = _sort_parts(sort, p)
    kept = filter_predicate(p, filters)
    sql = f"""
WITH RECURSIVE walk AS (
    SELECT d.doc_technical_key AS id, d.parent AS anchor, {hit} AS hit
    FROM document d
    LEFT JOIN functional_type ft ON ft.id = d.functional_type_ref
    WHERE d.parent = ANY({par}::uuid[]) AND d.data_block_ref = {blk} AND NOT d.is_list_view
    UNION ALL
    SELECT d.doc_technical_key, w.anchor, {hit}
    FROM document d
    JOIN walk w ON d.parent = w.id
    LEFT JOIN functional_type ft ON ft.id = d.functional_type_ref
    WHERE NOT w.hit AND NOT w.id = ANY({par}::uuid[])
      AND d.data_block_ref = {blk} AND NOT d.is_list_view
) CYCLE id SET is_cycle USING path
SELECT w.anchor, {_COLUMNS}
FROM walk w
JOIN document d ON d.doc_technical_key = w.id
LEFT JOIN functional_type ft ON ft.id = d.functional_type_ref{join}
WHERE w.hit AND {kept}
ORDER BY w.anchor, {order}
"""
    return sql, p.values
