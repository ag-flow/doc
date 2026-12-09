"""Dépôt des vues de liste d'un template dans les blocs de ses types (T5).

Deux moments (I2) :
- l'import du template (`import_template_views`), dans SA transaction, après
  l'écriture des types : validation des vues contre le workspace, copie au
  workspace (I3), puis réconciliation des blocs existants — sauf pour l'import
  fait par la création d'un bloc, qui ne touche à aucun autre bloc ;
- la création d'un bloc (`deposit_on_new_block`), dans la transaction de création :
  les vues du template de son type, lues dans la copie I3 — jamais le disque.

Ce module orchestre ; la table de décision est dans `list_view_plan`, le SQL dans
`list_view_store`. Une vue déposée est un document de vue ordinaire (T1) : aucun
événement d'outbox, comme à la création d'une vue à la main.
"""

from __future__ import annotations

import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

import asyncpg
import structlog

from docflow.codecs.table_schema import yaml_io
from docflow.documents.list_view_validation import SchemaProps, check_cross_refs, load_schema
from docflow.documents.slug import next_free_child_suffix
from docflow.list_views.service import insert_list_view, replace_list_view
from docflow.templates import list_view_store as store
from docflow.templates.bundle import (
    TemplateView,
    TemplateViewError,
    parse_view,
    view_file,
    view_fingerprint,
)
from docflow.templates.list_view_plan import (
    DecisionDefaults,
    ListViewDecisions,
    PlanItem,
    Trace,
    cited_types,
    classify,
    resolve_decisions,
    targets,
)
from docflow.templates.models import ResolvedType, Template

log = structlog.get_logger(__name__)


@dataclass
class _Step:
    """Une ligne du plan et ce qu'il faut pour l'exécuter."""

    item: PlanItem
    block: store.BlockRef
    view: TemplateView
    trace: Trace | None


async def import_template_views(
    conn: asyncpg.Connection,
    wk: uuid.UUID,
    template: Template,
    resolved: list[ResolvedType],
    views: Mapping[str, TemplateView],
    decisions: ListViewDecisions,
    *,
    dry_run: bool,
    require_decisions: bool = False,
    reconcile_blocks: bool = True,
    defaults: DecisionDefaults = "standard",
) -> list[PlanItem]:
    """Valide, copie (I3) puis réconcilie. Même chemin en `dry_run`, sans écriture.

    `TemplateViewError` si une vue cite un type ou une propriété que ni le
    workspace ni le template ne fournissent : l'appelant annule l'import entier.
    `require_decisions` : aucun défaut ne répond à une question — sans réponse,
    l'import réel lève `ListViewDecisionsRequiredError` (le dry_run, qui sert à
    connaître les questions, ne refuse jamais pour une réponse manquante).
    `reconcile_blocks=False` : validation et copie seules, aucun bloc existant
    n'est touché (plan vide). `defaults` : réponse aux questions sans réponse
    (`prudent` : aucune vue modifiée ou supprimée n'est touchée)."""
    ordered = [views[slug] for slug in template.list_views]
    types, props = await load_schema(conn, wk)
    _add_template_types(types, props, resolved)
    for view in ordered:
        issues = _schema_issues(view, types, props)
        if issues:
            file = view_file(template.template, view.slug)
            raise TemplateViewError(
                f"vue '{view.slug}' invalide pour ce workspace ({file}) — corrigez ce fichier : "
                + " ; ".join(issues),
                file=file,
                issues=issues,
            )
    if not dry_run:
        await store.replace_workspace_copy(conn, wk, template.template, ordered)
    if not reconcile_blocks:
        return []
    blocks = await store.template_blocks(conn, wk, template.template, [rt.slug for rt in resolved])
    parents = await store.type_parents(conn, wk)
    for rt in resolved:  # en dry_run, les types du template ne sont pas encore écrits
        parents.setdefault(rt.slug, rt.parent)
    steps = await _plan(conn, template.template, ordered, blocks, parents)
    resolve_decisions(
        [s.item for s in steps],
        decisions,
        require_explicit=require_decisions and not dry_run,
        defaults=defaults,
    )
    await _execute(conn, wk, template.template, steps, dry_run=dry_run)
    return [s.item for s in steps]


async def deposit_on_new_block(
    conn: asyncpg.Connection, wk: uuid.UUID, block_id: uuid.UUID
) -> list[PlanItem]:
    """Dépose dans un bloc qui vient d'être créé les vues du template de son type.

    I8 : une vue devenue invalide pour le workspace n'est pas déposée (avertissement
    journalisé) et la création du bloc réussit ; le prochain import la refusera."""
    block, template_slug = await store.block_with_template(conn, block_id)
    if template_slug is None:
        return []
    types, props = await load_schema(conn, wk)
    views: list[TemplateView] = []
    for view_slug, content in await store.workspace_copy(conn, wk, template_slug):
        view = _usable_copy(template_slug, view_slug, content, types, props, block.slug)
        if view is not None:
            views.append(view)
    steps = await _plan(conn, template_slug, views, [block], await store.type_parents(conn, wk))
    resolve_decisions([s.item for s in steps], {})
    await _execute(conn, wk, template_slug, steps, dry_run=False)
    return [s.item for s in steps]


def _add_template_types(types: set[str], props: SchemaProps, resolved: list[ResolvedType]) -> None:
    """Complète le schéma du workspace des types que le template apporte."""
    for rt in resolved:
        types.add(rt.slug)
        known = props.setdefault(rt.slug, {})
        for prop in rt.properties:
            db_type, db_values = known.get(prop.slug, (prop.type, False))
            known[prop.slug] = (db_type, db_values or bool(prop.allowed_values))


def _schema_issues(view: TemplateView, types: set[str], props: SchemaProps) -> list[str]:
    errors = check_cross_refs(yaml_io.load(view.content), types, props)
    return [f"{e.path} : {e.message}" for e in errors]


def _usable_copy(
    template_slug: str,
    view_slug: str,
    content: str,
    types: set[str],
    props: SchemaProps,
    block_slug: str,
) -> TemplateView | None:
    try:
        view = parse_view(template_slug, view_slug, content)
    except TemplateViewError as exc:
        log.warning(
            "template_list_view_not_deposited",
            template=template_slug,
            view=view_slug,
            block=block_slug,
            issues=exc.issues,
            exc_info=True,
        )
        return None
    issues = _schema_issues(view, types, props)
    if issues:
        log.warning(
            "template_list_view_not_deposited",
            template=template_slug,
            view=view_slug,
            block=block_slug,
            issues=issues,
        )
        return None
    return view


async def _plan(
    conn: asyncpg.Connection,
    template_slug: str,
    views: Sequence[TemplateView],
    blocks: Sequence[store.BlockRef],
    parents: Mapping[str, str | None],
) -> list[_Step]:
    """Bloc × vue (I1), classés par la table de décision. Lecture seule.

    Une vue « faite main » est une vue du bloc sans trace de dépôt de ce template :
    un dépôt suffixé (`backlog-2`) n'en est pas une, même si le slug propre d'une
    autre vue du template l'égale."""
    if not views or not blocks:
        return []
    block_ids = [b.id for b in blocks]
    traces = await store.traces(conn, block_ids, template_slug)
    deposited = {(bid, t.document_ref) for (bid, _), t in traces.items() if t.document_ref}
    held = await store.view_slugs(conn, block_ids)
    current = await store.current_views(
        conn, [t.document_ref for t in traces.values() if t.document_ref is not None]
    )
    steps: list[_Step] = []
    for block in blocks:
        for view in views:
            if not targets(cited_types(view), block.type_slug, parents):
                continue
            trace = traces.get((block.id, view.slug))
            own = trace.document_ref if trace else None
            holder = held.get((block.id, view.slug))
            slug, content = current.get(own, (None, None)) if own else (None, None)
            item = classify(
                block.slug,
                view,
                trace,
                view_fingerprint(content) if content is not None else None,
                holder is not None and (block.id, holder) not in deposited,
            )
            item.document_slug = slug
            steps.append(_Step(item, block, view, trace))
    return steps


async def _execute(
    conn: asyncpg.Connection,
    wk: uuid.UUID,
    template_slug: str,
    steps: list[_Step],
    *,
    dry_run: bool,
) -> None:
    """Applique le plan — ou, en `dry_run`, calcule seulement les slugs qu'il poserait.

    Les slugs promis dans ce passage sont retenus : à blanc, deux dépôts de même
    base ne s'annoncent pas sous le même slug ; en réel, la base les voit déjà."""
    promised: set[str] = set()
    for step in steps:
        item = step.item
        if item.action in ("deposited", "restored"):
            # Re-vérification juste avant d'écrire : une vue faite main a pu prendre
            # le slug depuis le plan ; elle reste intacte. Un dépôt de ce template
            # (de ce passage compris) n'en est jamais une : il ne fait que suffixer.
            if await store.manual_view_holds_slug(
                conn, step.block.id, step.view.slug, template_slug
            ):
                item.plan, item.action, item.decision = "skipped_manual", "none", None
                continue
            suffix = await next_free_child_suffix(conn, wk, None, step.view.slug, promised)
            slug = step.view.slug if suffix == 0 else f"{step.view.slug}-{suffix}"
            promised.add(slug)
            item.document_slug = slug
            if not dry_run:
                await _deposit(conn, wk, template_slug, step, slug)
        elif dry_run:
            continue
        elif item.action == "overwritten" and item.document_id is not None:
            assert step.trace is not None
            await replace_list_view(conn, item.document_id, step.view.name, step.view.content, None)
            await store.set_trace_hash(conn, step.trace.id, step.view.fingerprint)
        elif item.plan == "unchanged" and step.trace is not None:
            # Le bloc a déjà le contenu du template : la trace suit, pour que
            # « modifiée dans le bloc » reste juste au prochain écart.
            if step.trace.deposited_hash != step.view.fingerprint:
                await store.set_trace_hash(conn, step.trace.id, step.view.fingerprint)


async def _deposit(
    conn: asyncpg.Connection, wk: uuid.UUID, template_slug: str, step: _Step, slug: str
) -> None:
    row = await insert_list_view(
        conn, wk, step.block.id, step.view.name, slug, step.view.content, None
    )
    step.item.document_id = row["id"]
    await store.save_trace(
        conn, wk, step.block.id, template_slug, step.view.slug, row["id"], step.view.fingerprint
    )
