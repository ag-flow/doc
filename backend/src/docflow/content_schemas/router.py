"""Lecture d'un content schema par type de contenu (F11 — Task 8).

Contrat consommé par le front : la surface d'édition d'un type de contenu lit
ici le schéma stocké pour en dériver son vocabulaire (types, cardinalités…) au
lieu de le câbler. Lecture seule, réservée à un utilisateur authentifié.

Le schéma retourné est celui PAR DÉFAUT de la famille (rattaché à aucun type
fonctionnel) — c'est le vocabulaire commun qu'une surface affiche.
"""

from __future__ import annotations

import re
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

from docflow.auth.deps import require_authenticated
from docflow.content_schemas.store import get_schema_for_content_type
from docflow.schemas.auth import AuthUser

router = APIRouter(tags=["content-schemas"])

#: Slug de type de contenu (ex. `table-schema`) — validé avant usage.
_CONTENT_TYPE_RE = re.compile(r"^[a-z0-9][a-z0-9_-]*$")


class ContentSchemaOut(BaseModel):
    """Content schema servi au front : son draft figé et le JSON Schema stocké."""

    content_type: str
    draft: str
    json_schema: dict[str, Any]


@router.get("/content-schemas/{content_type}", response_model=ContentSchemaOut)
async def get_content_schema(
    content_type: str,
    request: Request,
    _: AuthUser = Depends(require_authenticated),
) -> ContentSchemaOut:
    """Content schema par défaut d'un type de contenu. 404 si aucun n'est enregistré."""
    if not _CONTENT_TYPE_RE.match(content_type):
        raise HTTPException(status_code=422, detail="type de contenu invalide")
    async with request.app.state.pool.acquire() as conn:
        schema = await get_schema_for_content_type(conn, content_type)
    if schema is None:
        raise HTTPException(
            status_code=404, detail=f"aucun content schema pour « {content_type} »"
        )
    return ContentSchemaOut(
        content_type=content_type, draft=schema.draft, json_schema=schema.root
    )
