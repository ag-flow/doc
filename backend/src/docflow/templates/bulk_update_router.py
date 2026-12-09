"""Routes REST de la mise à jour groupée des templates (page Workspaces).

`/api/me/…` : l'opération porte sur les workspaces dont l'utilisateur connecté est
propriétaire, jamais sur un workspace désigné par l'appelant. Même bibliothèque
que les autres routes de templates (`router.library_dir()`).

Clé API : profil admin exigé, comme l'import de template — une clé scopée ne doit
pas atteindre, par le périmètre « propriétaire », des workspaces hors de ses scopes.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request

from docflow.auth.deps import require_api_key_admin_write, require_authenticated
from docflow.schemas.auth import AuthUser
from docflow.templates import bulk_update
from docflow.templates import router as rest
from docflow.templates.bulk_update_schemas import (
    TemplateUpdateApplyIn,
    TemplateUpdateItem,
    TemplateUpdateResult,
)

router = APIRouter(tags=["templates"])


async def _owner(request: Request, user: AuthUser = Depends(require_authenticated)) -> AuthUser:
    """Utilisateur authentifié ; pour une clé API, profil admin. Le contrôle de clé
    passe APRÈS la résolution de l'utilisateur : c'est elle qui pose les scopes."""
    require_api_key_admin_write(request)
    return user


@router.get("/me/template-updates", response_model=list[TemplateUpdateItem])
async def list_template_updates(
    request: Request, user: AuthUser = Depends(_owner)
) -> list[TemplateUpdateItem]:
    """Mises à jour candidates, sans analyse : ce que compte le bouton."""
    return await bulk_update.list_candidates(request.app.state.pool, user.id, rest.library_dir())


@router.get("/me/template-updates/preview", response_model=list[TemplateUpdateResult])
async def preview_template_updates(
    request: Request, user: AuthUser = Depends(_owner)
) -> list[TemplateUpdateResult]:
    """Ce que l'exécution ferait, entrée par entrée (`ready` / `blocked`). N'écrit rien."""
    return await bulk_update.preview(request.app.state.pool, user.id, rest.library_dir())


@router.post("/me/template-updates/apply", response_model=list[TemplateUpdateResult])
async def apply_template_updates(
    body: TemplateUpdateApplyIn, request: Request, user: AuthUser = Depends(_owner)
) -> list[TemplateUpdateResult]:
    """Exécute la liste confirmée (`updated` / `skipped` / `failed`), et rien d'autre."""
    return await bulk_update.apply(request.app.state.pool, user.id, rest.library_dir(), body.items)
