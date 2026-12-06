"""Vues de liste d'un bloc — API REST (épic Vues de liste, T4).

Lecture pour tout membre du workspace, écriture pour qui a le droit d'écrire
dans le bloc — les mêmes droits que les documents du bloc (c'en est un).
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request

from docflow.auth.deps import check_api_key_scope, require_authenticated
from docflow.list_views import service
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
