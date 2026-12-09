"""Action en masse d'une vue de liste : un tag appliqué aux objets cochés (épic Vues de liste, T4).

Bouton enfoncé, cliquer un tag d'un filtre applique sa valeur, EN UNE OPÉRATION,
aux objets cochés du type que vise ce filtre — et à eux seuls :

- un objet coché d'un autre type garde sa valeur (`skipped`) ;
- un objet que la vue n'affiche pas — hors de ses niveaux, ou masqué, lui ou un
  parent, par les tags actifs — n'est jamais modifié (`hidden`) : ce qu'on ne
  voit pas ne change pas ;
- un objet qui a déjà la valeur n'est pas réécrit (`unchanged`) : rejouer la même
  action ne produit ni erreur ni doublon d'event.

Une seule transaction : un objet qui ne peut pas être écrit annule tout, avec un
message qui le nomme. Chaque écriture passe par `write_property_value`, le chemin
de l'écriture unitaire : mêmes contrôles, mêmes traces (journal, `auto_now`,
event `propertyChanged`). Les objets sont écrits dans l'ordre de leur id, pour
que deux actions concurrentes verrouillent dans le même ordre.
"""

from __future__ import annotations

import uuid
from typing import Any

import asyncpg
import structlog
from fastapi import HTTPException
from pydantic import BaseModel, Field

from docflow.db.helpers import require_workspace
from docflow.documents.block_query import _resolve_block
from docflow.documents.service import write_property_value
from docflow.list_views import render, render_filters, render_sql
from docflow.list_views.render_filters import ActiveFilter
from docflow.list_views.render_schemas import TITLE_SORT, ListViewFilter
from docflow.list_views.render_sql import Sort
from docflow.schemas.property_value import PropertyValueSet

log = structlog.get_logger(__name__)

#: Au-delà, la sélection n'est plus « ce qu'on voit » : 422 plutôt qu'une
#: transaction démesurée.
MAX_DOCUMENTS = 2000

_SELECT_DOCS = """
SELECT d.doc_technical_key AS id, d.title, ft.slug AS type_slug
FROM document d
LEFT JOIN functional_type ft ON ft.id = d.functional_type_ref
WHERE d.doc_technical_key = ANY($1::uuid[]) AND d.data_block_ref = $2 AND NOT d.is_list_view
"""

_SELECT_CURRENT = """
SELECT pv.document_ref, pav.slug
FROM properties_values pv
JOIN properties_defs pd ON pd.id = pv.property_def_ref
JOIN properties_value_version pvv
    ON pvv.property_value_ref = pv.id AND pvv.version_number = pv.version
JOIN properties_allowed_values pav ON pav.id = pvv.allowed_value_ref
WHERE pv.document_ref = ANY($1::uuid[]) AND pd.slug = $2
"""


class BulkSetIn(BaseModel):
    """Le tag cliqué (`filter_index` + `value`), les objets cochés, et les tags
    actifs de la vue au moment du clic (même forme que `f` du rendu)."""

    model_config = {"extra": "forbid"}

    filter_index: int = Field(ge=0)
    value: str = Field(pattern=r"^[a-z0-9][a-z0-9_-]*$", max_length=100)
    document_ids: list[uuid.UUID] = Field(max_length=MAX_DOCUMENTS)
    filters: list[str] = Field(default_factory=list, max_length=100)


class BulkSetOut(BaseModel):
    """Bilan : modifiés, et cochés laissés tels quels avec la raison."""

    changed: int
    unchanged: int
    skipped: int
    hidden: int


def _target(shown: list[ListViewFilter], index: int, value: str) -> ListViewFilter:
    """Le filtre du tag cliqué ; 422 si le rang ou la valeur n'en est pas un tag."""
    if index >= len(shown):
        raise HTTPException(
            status_code=422,
            detail=f"filtre inconnu : rang {index} ; la vue en déclare {len(shown)}",
        )
    target = shown[index]
    tags = [t.slug for t in target.values]
    if value not in tags:
        raise HTTPException(
            status_code=422,
            detail=(
                f"tag inconnu pour le filtre {index} ({target.type_slug}.{target.property}) : "
                f"{value} ; tags : {', '.join(tags) or '(aucun)'}"
            ),
        )
    return target


async def _displayed(
    conn: asyncpg.Connection,
    block_id: uuid.UUID,
    levels: list[dict[str, Any]],
    filters: list[ActiveFilter],
) -> set[uuid.UUID]:
    """Ids que la vue affiche avec ces tags actifs, tous niveaux et toutes pages :
    les requêtes mêmes du rendu, pour que « affiché » ait un seul sens."""
    first_in = levels[0].get("in")
    roots_only = first_in is None and len(levels) > 1
    sql, args = render_sql.first_level_ids(block_id, first_in, roots_only, filters)
    current = [r["id"] for r in await conn.fetch(sql, *args)]
    shown = set(current)
    for level in levels[1:]:
        if not current:
            break
        sql, args = render_sql.next_level(
            block_id, current, level.get("in"), filters, Sort(TITLE_SORT, False)
        )
        current = [r["id"] for r in await conn.fetch(sql, *args)]
        shown.update(current)
    return shown


async def _picked(
    conn: asyncpg.Connection, block_id: uuid.UUID, ids: list[uuid.UUID]
) -> dict[uuid.UUID, asyncpg.Record]:
    """Les objets cochés ; 422 si l'un n'est pas un objet de ce bloc."""
    rows = {r["id"]: r for r in await conn.fetch(_SELECT_DOCS, ids, block_id)}
    missing = [str(i) for i in ids if i not in rows]
    if missing:
        raise HTTPException(
            status_code=422,
            detail=f"objet introuvable dans ce bloc : {', '.join(missing)} ; rien n'est modifié",
        )
    return rows


async def _write(
    conn: asyncpg.Connection, ws_slug: str, doc: asyncpg.Record, prop: str, value: str
) -> None:
    """Écrit la valeur sur un objet ; une erreur nomme l'objet et annule tout."""
    data = PropertyValueSet(allowed_value_slug=value, expected_version=0)
    try:
        await write_property_value(conn, ws_slug, doc["id"], prop, data, force=True)
    except HTTPException as exc:
        # Un 409 porte l'état courant (dict) : c'est une écriture concurrente.
        reason = exc.detail if isinstance(exc.detail, str) else "modifié en même temps ailleurs"
        raise HTTPException(
            status_code=exc.status_code,
            detail=f"« {doc['title']} » ne peut pas être modifié : {reason} ; rien n'est modifié",
        ) from exc


async def bulk_set(
    pool: asyncpg.Pool,
    ws_slug: str,
    block_slug: str,
    view_id: uuid.UUID,
    body: BulkSetIn,
) -> BulkSetOut:
    """Applique le tag `body.value` du filtre `body.filter_index` aux objets cochés."""
    ids = sorted(set(body.document_ids))
    counts = {"changed": 0, "unchanged": 0, "skipped": 0, "hidden": 0}
    async with pool.acquire() as conn, conn.transaction():
        wk = await require_workspace(conn, ws_slug, allow_archived=False)
        block_id = await _resolve_block(conn, wk, block_slug)
        view = await render.load_view(conn, ws_slug, block_id, view_id)
        active = render_filters.parse_active(body.filters, view)
        shown, applied = await render_filters.load_filters(conn, wk, view, active)
        target = _target(shown, body.filter_index, body.value)
        docs = await _picked(conn, block_id, ids)
        displayed = await _displayed(conn, block_id, view["levels"], applied)
        current = {
            r["document_ref"]: r["slug"]
            for r in await conn.fetch(_SELECT_CURRENT, ids, target.property)
        }
        for doc_id in ids:
            doc = docs[doc_id]
            if doc_id not in displayed:
                counts["hidden"] += 1
            elif doc["type_slug"] != target.type_slug:
                counts["skipped"] += 1
            elif current.get(doc_id) == body.value:
                counts["unchanged"] += 1
            else:
                await _write(conn, ws_slug, doc, target.property, body.value)
                counts["changed"] += 1
    log.info(
        "list_view_bulk_set",
        workspace=ws_slug,
        block=block_slug,
        view_id=str(view_id),
        property=target.property,
        **counts,
    )
    return BulkSetOut(**counts)
