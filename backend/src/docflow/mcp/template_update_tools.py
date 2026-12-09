"""Tools MCP de la mise à jour groupée des templates (miroir de `/api/me/template-updates`).

Le périmètre est celui du porteur de la session (`require_identity`) : les
workspaces dont il est propriétaire, jamais un workspace passé en argument. Les
deux outils sont dans `_ADMIN_TOOLS` du serveur : une clé API non admin est
refusée, comme pour `import_template`. Bibliothèque : celle du catalogue partagé.
"""

from __future__ import annotations

import json

import asyncpg
from mcp.types import TextContent, Tool
from pydantic import ValidationError

from docflow.mcp import errors
from docflow.mcp.session import require_identity
from docflow.templates import bulk_update, catalog
from docflow.templates.bulk_update_schemas import TemplateUpdateApplyIn, TemplateUpdateResult

_ITEM = {
    "type": "object",
    "properties": {
        "workspace": {"type": "string", "description": "Slug du workspace"},
        "template": {"type": "string", "description": "Slug du template"},
        "from_version": {"type": "integer", "description": "Version importée annoncée"},
        "to_version": {"type": "integer", "description": "Version de bibliothèque annoncée"},
    },
    "required": ["workspace", "template", "from_version", "to_version"],
}

TEMPLATE_UPDATE_TOOLS: list[Tool] = [
    Tool(
        name="preview_template_updates",
        description=(
            "Aperçu de la mise à jour groupée des templates : pour chaque workspace dont "
            "l'appelant est PROPRIÉTAIRE (non archivé), chaque template importé dont la "
            "bibliothèque porte une version plus récente. Lecture seule — la mise à jour est "
            "jouée puis annulée, workspace par workspace, dans l'ordre des dépendances. "
            "Retourne une liste {workspace, template, from_version, to_version, status "
            "(ready|blocked), reason, adds, soft_updates, untouched_views [{block, view, "
            "situation: modified|deleted}]}. Vues de liste : règle prudente, une vue modifiée "
            "dans un bloc est gardée, une vue supprimée n'est pas remise."
        ),
        inputSchema={"type": "object", "properties": {}},
    ),
    Tool(
        name="apply_template_updates",
        description=(
            "Exécute la mise à jour groupée confirmée : `items` reprend les entrées `ready` "
            "de preview_template_updates (workspace, template, from_version, to_version). "
            "ÉCRITURE. Rien d'autre n'est mis à jour ; chaque entrée a sa transaction (un échec "
            "n'arrête pas les autres) et est ignorée si la situation a changé depuis l'aperçu "
            "ou si le workspace n'appartient pas à l'appelant. Retourne la liste des résultats, "
            "status updated|skipped|failed avec reason. Rejouée, n'écrit plus rien."
        ),
        inputSchema={
            "type": "object",
            "properties": {"items": {"type": "array", "items": _ITEM}},
            "required": ["items"],
        },
    ),
]


def _text(data: object) -> list[TextContent]:
    return [TextContent(type="text", text=json.dumps(data, default=str))]


def _dump(results: list[TemplateUpdateResult]) -> list[TextContent]:
    return _text([r.model_dump(mode="json") for r in results])


async def handle_preview_template_updates(
    pool: asyncpg.Pool, _args: dict[str, object]
) -> list[TextContent]:
    user = require_identity()
    return _dump(await bulk_update.preview(pool, user.id, catalog.TEMPLATES_DIR))


async def handle_apply_template_updates(
    pool: asyncpg.Pool, args: dict[str, object]
) -> list[TextContent]:
    try:
        body = TemplateUpdateApplyIn.model_validate({"items": args.get("items")})
    except ValidationError as e:
        return _text(
            errors.err(errors.INVALID, "items invalide", issues=e.errors(include_url=False))
        )
    user = require_identity()
    return _dump(await bulk_update.apply(pool, user.id, catalog.TEMPLATES_DIR, body.items))
