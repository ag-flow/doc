"""DTO de l'adresse publique de l'instance (admin superadmin)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel

# env = PUBLIC_BASE_URL · interface = réglage du superadmin · derived = déduite
# des requêtes passées par le proxy (non garantie) · none = aucune.
AddressOrigin = Literal["env", "interface", "derived", "none"]


class ResolvedAddress(BaseModel):
    url: str | None
    origin: AddressOrigin


class PublicAddressOut(BaseModel):
    """Adresse utilisée hors requête, et ce que deviendrait un effacement."""

    effective_url: str | None
    origin: AddressOrigin
    # Valeur en base, même ignorée parce que PUBLIC_BASE_URL est posé.
    stored_url: str | None
    after_clear: ResolvedAddress


class PublicAddressSet(BaseModel):
    model_config = {"extra": "forbid"}

    public_base_url: str


class PublicAddressChecked(BaseModel):
    """Forme canonique d'une saisie valide (rien n'a été écrit)."""

    url: str
