"""Import d'un template par la création d'un bloc (`template_slug`, REST et MCP).

La création d'un bloc ne modifie aucun autre bloc. L'import qu'elle déclenche
s'assure que les types du template existent ; il ne réécrit la copie des vues au
workspace (I3) que si une version est réellement importée ; il ne réconcilie pas
les blocs existants — le bloc créé reçoit ses vues ensuite, par
`list_view_deposit.deposit_on_new_block`, lues dans cette copie.

Une version plus récente déjà enregistrée n'empêche pas la création :
`VersionConflictError` est avalée. L'import tourne donc dans un point de
sauvegarde (transaction imbriquée) : l'erreur l'annule entier — types, copie I3
compris — avant d'être avalée, et la transaction de création continue.
"""

from __future__ import annotations

import uuid

import asyncpg

from docflow.templates.bundle import TemplateBundle
from docflow.templates.importer import VersionConflictError, _run_import_tx
from docflow.templates.inheritance import resolve


async def import_for_new_block(
    conn: asyncpg.Connection, wk: uuid.UUID, ws_slug: str, bundle: TemplateBundle
) -> None:
    """Importe le template dans la transaction de création du bloc, sans toucher
    aux blocs existants. Les autres refus de l'import remontent à l'appelant."""
    template = bundle.template
    resolved = resolve(template)
    try:
        async with conn.transaction():  # point de sauvegarde
            await _run_import_tx(
                conn,
                str(wk),
                ws_slug,
                template,
                resolved,
                dry_run=False,
                views=bundle.views,
                reconcile_blocks=False,
            )
    except VersionConflictError:
        pass  # version plus récente déjà installée : rien de cet import ne reste
