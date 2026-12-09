"""Mise à jour groupée des templates des workspaces dont l'utilisateur est propriétaire.

Trois gestes, mêmes règles pour REST et MCP :
- `list_candidates` : les couples (workspace, template) dont la bibliothèque porte
  une version plus récente que celle importée — lecture seule, sans analyse ;
- `preview` : chaque mise à jour jouée pour de vrai, workspace par workspace, dans
  une transaction ANNULÉE à la fin. Une analyse par `dry_run` isolé ne verrait pas
  l'enchaînement : un template dépendant s'analyse ici sur l'état que la mise à
  jour de sa dépendance produit ;
- `apply` : la liste confirmée, et rien d'autre. Chaque couple a sa transaction, où
  l'on revérifie d'abord que rien n'a changé depuis l'aperçu : un échec n'écrit rien
  pour ce couple et n'arrête pas les autres.

Périmètre : `workspace.owner_id` = l'utilisateur — être admin ne l'élargit pas — et
workspace non archivé (lecture seule). Vues de liste : règle prudente, aucune question.
Dans un workspace, un template requis par un autre (`requires`) passe avant lui.
"""

from __future__ import annotations

import pathlib
import uuid
from collections.abc import Iterable
from itertools import groupby

import asyncpg
import structlog

from docflow.templates.bulk_update_library import Library, load_library
from docflow.templates.bulk_update_report import failure_reason, success_fields
from docflow.templates.bulk_update_schemas import (
    TemplateUpdateItem,
    TemplateUpdateRef,
    TemplateUpdateResult,
    UpdateStatus,
)
from docflow.templates.bundle import TemplateBundle
from docflow.templates.importer import ImportReport, _run_import_tx
from docflow.templates.inheritance import resolve

log = structlog.get_logger(__name__)

_OWNED_IMPORTS = """
SELECT w.slug, w.label, i.template, i.version
FROM workspace w
JOIN workspace_template_import i ON i.workspace_technical_key = w.workspace_technical_key
WHERE w.owner_id = $1 AND w.archived_at IS NULL
ORDER BY w.slug, i.template
"""

#: Raisons d'une entrée confirmée ignorée. Workspace inexistant ou d'un autre : même
#: message, pour ne pas révéler qu'un workspace existe.
NOT_FOUND = "workspace introuvable"
ARCHIVED = "workspace archivé (lecture seule)"
STALE = "changé depuis l'aperçu"
LIBRARY_CHANGED = "template modifié dans la bibliothèque pendant l'opération : relancez"


def _dependency_order(
    items: list[TemplateUpdateItem], library: Library
) -> list[TemplateUpdateItem]:
    """Par workspace (ordre de slug), chaque template après ceux qu'il requiert."""
    ordered: list[TemplateUpdateItem] = []
    for _, group in groupby(items, key=lambda i: i.workspace):
        remaining = list(group)
        while remaining:
            waiting = {i.template for i in remaining}
            ready = [i for i in remaining if not waiting & set(_requires(library, i))]
            # Cycle de `requires` : l'import le refusera de lui-même, l'ordre n'y peut rien.
            ready = ready or remaining
            ordered.extend(ready)
            remaining = [i for i in remaining if i not in ready]
    return ordered


def _requires(library: Library, item: TemplateUpdateItem) -> list[str]:
    tpl = library.template(item.template)
    return [r for r in (tpl.requires if tpl else []) if r != item.template]


async def _candidates(
    pool: asyncpg.Pool, user_id: uuid.UUID, library: Library
) -> list[TemplateUpdateItem]:
    items: list[TemplateUpdateItem] = []
    for row in await pool.fetch(_OWNED_IMPORTS, user_id):
        tpl = library.template(row["template"])
        if tpl is None or tpl.version <= row["version"]:
            continue  # retiré de la bibliothèque, ou déjà à jour
        items.append(
            TemplateUpdateItem(
                workspace=row["slug"],
                workspace_label=row["label"],
                template=row["template"],
                template_label=tpl.label,
                from_version=row["version"],
                to_version=tpl.version,
            )
        )
    return _dependency_order(items, library)


async def list_candidates(
    pool: asyncpg.Pool, user_id: uuid.UUID, directory: pathlib.Path
) -> list[TemplateUpdateItem]:
    """Mises à jour candidates des workspaces de l'utilisateur, dans l'ordre d'exécution."""
    return await _candidates(pool, user_id, await load_library(directory))


async def _import(
    conn: asyncpg.Connection, wk: uuid.UUID, ws_slug: str, bundle: TemplateBundle
) -> ImportReport:
    """L'import d'un couple dans un point de sauvegarde : un échec n'annule que lui."""
    async with conn.transaction():
        return await _run_import_tx(
            conn,
            str(wk),
            ws_slug,
            bundle.template,
            resolve(bundle.template),
            dry_run=False,
            views=bundle.views,
            list_view_defaults="prudent",
        )


def _result(
    item: TemplateUpdateItem | TemplateUpdateRef,
    status: UpdateStatus,
    reason: str | None = None,
    report: ImportReport | None = None,
) -> TemplateUpdateResult:
    # Une entrée brute (hors candidats) n'a pas de libellé : rien à révéler.
    known = item if isinstance(item, TemplateUpdateItem) else None
    return TemplateUpdateResult(
        workspace=item.workspace,
        workspace_label=known.workspace_label if known else None,
        template=item.template,
        template_label=known.template_label if known else None,
        from_version=item.from_version,
        to_version=item.to_version,
        status=status,
        reason=reason,
        **(success_fields(report) if report else {}),
    )


async def _attempt(
    conn: asyncpg.Connection,
    wk: uuid.UUID,
    item: TemplateUpdateItem,
    library: Library,
    *,
    done: UpdateStatus,
    failed: UpdateStatus,
) -> TemplateUpdateResult:
    """Importe un couple ; toute erreur devient la raison de l'entrée, sans rien écrire."""
    bundle = await library.bundle(item.template)
    if bundle is None or isinstance(bundle, Exception):
        return _result(item, failed, failure_reason(bundle, item))
    if bundle.template.version != item.to_version:  # fichier réécrit entre deux lectures
        return _result(item, failed, LIBRARY_CHANGED)
    try:
        report = await _import(conn, wk, item.workspace, bundle)
    except Exception as e:
        return _result(item, failed, failure_reason(e, item))
    return _result(item, done, report=report)


async def _simulate(
    pool: asyncpg.Pool, group: list[TemplateUpdateItem], library: Library
) -> list[TemplateUpdateResult]:
    """Joue les mises à jour d'un workspace dans l'ordre, puis annule TOUT."""
    async with pool.acquire() as conn:
        tx = conn.transaction()
        await tx.start()
        try:
            wk: uuid.UUID = await conn.fetchval(
                "SELECT workspace_technical_key FROM workspace WHERE slug = $1", group[0].workspace
            )
            return [
                await _attempt(conn, wk, item, library, done="ready", failed="blocked")
                for item in group
            ]
        finally:
            await tx.rollback()


async def preview(
    pool: asyncpg.Pool, user_id: uuid.UUID, directory: pathlib.Path
) -> list[TemplateUpdateResult]:
    """Ce que l'exécution ferait, entrée par entrée. N'écrit rien."""
    library = await load_library(directory)
    items = await _candidates(pool, user_id, library)
    results: list[TemplateUpdateResult] = []
    for _, group in groupby(items, key=lambda i: i.workspace):
        results.extend(await _simulate(pool, list(group), library))
    return results


async def _apply_one(
    pool: asyncpg.Pool,
    user_id: uuid.UUID,
    item: TemplateUpdateItem | TemplateUpdateRef,
    library: Library,
) -> TemplateUpdateResult:
    async with pool.acquire() as conn, conn.transaction():
        row = await conn.fetchrow(
            "SELECT workspace_technical_key, archived_at FROM workspace"
            " WHERE slug = $1 AND owner_id = $2",
            item.workspace,
            user_id,
        )
        if row is None:
            return _result(item, "skipped", NOT_FOUND)
        if row["archived_at"] is not None:
            return _result(item, "skipped", ARCHIVED)
        wk: uuid.UUID = row["workspace_technical_key"]
        imported = await conn.fetchval(
            "SELECT version FROM workspace_template_import"
            " WHERE workspace_technical_key = $1 AND template = $2 FOR UPDATE",
            wk,
            item.template,
        )
        if imported != item.from_version or not isinstance(item, TemplateUpdateItem):
            return _result(item, "skipped", STALE)
        return await _attempt(conn, wk, item, library, done="updated", failed="failed")


def _execution_order(
    refs: Iterable[TemplateUpdateRef], candidates: list[TemplateUpdateItem]
) -> list[TemplateUpdateItem | TemplateUpdateRef]:
    """Les entrées confirmées dans l'ordre des candidats (dépendances d'abord). Une
    entrée qui ne correspond plus à un candidat garde sa forme brute : elle sera
    ignorée, après revérification, avec sa raison."""
    by_key = {(c.workspace, c.template, c.from_version, c.to_version): c for c in candidates}
    rank = {(c.workspace, c.template): n for n, c in enumerate(candidates)}
    resolved = [
        by_key.get((r.workspace, r.template, r.from_version, r.to_version), r) for r in refs
    ]
    return sorted(resolved, key=lambda i: rank.get((i.workspace, i.template), len(rank)))


async def apply(
    pool: asyncpg.Pool,
    user_id: uuid.UUID,
    directory: pathlib.Path,
    refs: list[TemplateUpdateRef],
) -> list[TemplateUpdateResult]:
    """Exécute la liste confirmée, et rien d'autre. Rejouée, elle n'écrit plus rien."""
    library = await load_library(directory)
    candidates = await _candidates(pool, user_id, library)
    results = [
        await _apply_one(pool, user_id, item, library)
        for item in _execution_order(refs, candidates)
    ]
    log.info(
        "template_bulk_update",
        user_id=str(user_id),
        updated=sum(r.status == "updated" for r in results),
        skipped=sum(r.status == "skipped" for r in results),
        failed=sum(r.status == "failed" for r in results),
    )
    return results
