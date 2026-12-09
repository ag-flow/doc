"""Vues de liste d'un bloc — API REST (épic Vues de liste, T4).

Lecture pour tout membre du workspace, écriture pour qui a le droit d'écrire
dans le bloc — les mêmes droits que les documents du bloc (c'en est un). Le rendu
d'une vue (`…/rows`) se lit avec les droits de lecture du bloc ; son action en
masse (`…/bulk-set`) s'exerce avec les droits d'écriture du bloc.
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query, Request

from docflow.auth.deps import check_api_key_scope, require_authenticated
from docflow.list_views import bulk, render, service
from docflow.list_views.bulk import BulkSetIn, BulkSetOut
from docflow.list_views.render_schemas import TITLE_SORT, ListViewRows, SortDir
from docflow.list_views.service import ListViewCreate, ListViewOut
from docflow.schemas.auth import AuthUser
from docflow.workspaces.access import require_ws_access

router = APIRouter(tags=["list-views"], dependencies=[Depends(require_ws_access)])


@router.get(
    "/workspaces/{ws_slug}/blocks/{block_slug}/list-views",
    response_model=list[ListViewOut],
)
async def list_views(
    ws_slug: str,
    block_slug: str,
    request: Request,
    _: AuthUser = Depends(require_authenticated),
) -> list[ListViewOut]:
    check_api_key_scope(request, ws_slug, block_slug)
    return await service.list_block_views(request.app.state.pool, ws_slug, block_slug)


@router.post(
    "/workspaces/{ws_slug}/blocks/{block_slug}/list-views",
    response_model=ListViewOut,
    status_code=201,
)
async def create_view(
    ws_slug: str,
    block_slug: str,
    body: ListViewCreate,
    request: Request,
    current: AuthUser = Depends(require_authenticated),
) -> ListViewOut:
    check_api_key_scope(request, ws_slug, block_slug, write=True)
    return await service.create_block_view(
        request.app.state.pool, ws_slug, block_slug, body, current.label
    )


@router.get(
    "/workspaces/{ws_slug}/blocks/{block_slug}/list-views/{view_id}/rows",
    response_model=ListViewRows,
)
async def view_rows(
    ws_slug: str,
    block_slug: str,
    view_id: uuid.UUID,
    request: Request,
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=100),
    sort: str = Query(TITLE_SORT, min_length=1, max_length=100),
    direction: SortDir = Query("asc", alias="dir"),
    f: list[str] = Query(default_factory=list),
    _: AuthUser = Depends(require_authenticated),
) -> ListViewRows:
    """Une page de la vue : niveau 1 paginé, niveaux suivants complets, tri serveur.

    `f=<rang>:<valeur>,<valeur>` (répétable) : tags actifs du filtre de ce rang."""
    check_api_key_scope(request, ws_slug, block_slug)
    return await render.render_view(
        request.app.state.pool,
        ws_slug,
        block_slug,
        view_id,
        page=page,
        page_size=page_size,
        sort=sort,
        direction=direction,
        active_filters=f,
    )


@router.post(
    "/workspaces/{ws_slug}/blocks/{block_slug}/list-views/{view_id}/bulk-set",
    response_model=BulkSetOut,
)
async def view_bulk_set(
    ws_slug: str,
    block_slug: str,
    view_id: uuid.UUID,
    body: BulkSetIn,
    request: Request,
    _: AuthUser = Depends(require_authenticated),
) -> BulkSetOut:
    """Applique un tag d'un filtre de la vue aux objets cochés, en une opération.

    Seuls changent les objets affichés du type que vise le filtre ; tout ou rien."""
    check_api_key_scope(request, ws_slug, block_slug, write=True)
    return await bulk.bulk_set(request.app.state.pool, ws_slug, block_slug, view_id, body)
