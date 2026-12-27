"""Router admin (superadmin) des réglages de l'instance.

Choisir l'adresse publique, c'est choisir où partent le retour Vault, l'OAuth MCP
et les liens signés, qui portent des jetons : lecture et écriture sont réservées
au superadmin, et une clé API à portée limitée ne peut pas écrire.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request

from docflow.auth.deps import require_superadmin, require_superadmin_write
from docflow.config.base_url import configured_base_url, derived_base_url
from docflow.instance_settings import public_address
from docflow.schemas.auth import AuthUser
from docflow.schemas.public_address import (
    PublicAddressChecked,
    PublicAddressOut,
    PublicAddressSet,
    ResolvedAddress,
)

router = APIRouter(tags=["instance"])
_SuperAdmin = Depends(require_superadmin)
_SuperAdminWrite = Depends(require_superadmin_write)


def _without_interface(settings: object) -> ResolvedAddress:
    """Adresse utilisée hors requête quand rien n'est réglé dans l'interface."""
    if configured := configured_base_url(settings):
        return ResolvedAddress(url=configured, origin="env")
    derived = derived_base_url()
    return ResolvedAddress(url=derived, origin="derived" if derived else "none")


async def _state(request: Request) -> PublicAddressOut:
    stored = await public_address.reload(request.app.state.pool)
    after_clear = _without_interface(request.app.state.settings)
    current = (
        ResolvedAddress(url=stored, origin="interface")
        if stored and after_clear.origin != "env"
        else after_clear
    )
    return PublicAddressOut(
        effective_url=current.url,
        origin=current.origin,
        stored_url=stored,
        after_clear=after_clear,
    )


@router.get("/admin/public-address", response_model=PublicAddressOut)
async def get_public_address(request: Request, _: AuthUser = _SuperAdmin) -> PublicAddressOut:
    return await _state(request)


def _validated(settings: object, raw: str) -> str:
    """Forme canonique de la saisie, ou refus nommé (409 si imposée, 422 sinon)."""
    if configured_base_url(settings):
        raise HTTPException(
            status_code=409,
            detail={
                "code": "imposed_by_env",
                "message": "Adresse imposée par PUBLIC_BASE_URL (fichier .env).",
            },
        )
    try:
        return public_address.normalize(raw, getattr(settings, "preview_base_url", None))
    except public_address.InvalidPublicAddress as exc:
        raise HTTPException(
            status_code=422, detail={"code": exc.code, "message": str(exc)}
        ) from exc


@router.post("/admin/public-address/check", response_model=PublicAddressChecked)
async def check_public_address(
    body: PublicAddressSet, request: Request, _: AuthUser = _SuperAdmin
) -> PublicAddressChecked:
    """Valide sans rien écrire : l'écran refuse une saisie AVANT de demander
    confirmation, sans recopier les règles de validation côté navigateur."""
    return PublicAddressChecked(url=_validated(request.app.state.settings, body.public_base_url))


@router.put("/admin/public-address", response_model=PublicAddressOut)
async def put_public_address(
    body: PublicAddressSet, request: Request, user: AuthUser = _SuperAdminWrite
) -> PublicAddressOut:
    url = _validated(request.app.state.settings, body.public_base_url)
    await public_address.store(request.app.state.pool, url, author=user.id)
    return await _state(request)


@router.delete("/admin/public-address", response_model=PublicAddressOut)
async def delete_public_address(
    request: Request, user: AuthUser = _SuperAdminWrite
) -> PublicAddressOut:
    # Permis même quand PUBLIC_BASE_URL est posé : effacer une valeur ignorée ne
    # change aucun lien et évite qu'elle ressurgisse le jour où il est retiré.
    await public_address.clear(request.app.state.pool, author=user.id)
    return await _state(request)
