"""Plan de dépôt des vues d'un template : qui reçoit quoi, et quoi demander (T5).

Partie PURE de la réconciliation — aucune connexion :
- I1, bloc cible : un bloc reçoit une vue si l'arborescence de son type contient
  tous les types que la vue cite ;
- table de décision bloc × vue, à partir de la trace de dépôt ;
- I5, décisions : défaut `keep` (vue différente) et `restore` (vue supprimée) ;
  une réponse qui ne correspond à aucune question posée est refusée. Quand
  l'appelant l'exige (l'interface), aucun défaut : une question sans réponse
  refuse aussi l'import. Défauts `prudent` (mise à jour groupée) : aucune vue
  modifiée ou supprimée dans le bloc n'est touchée (`keep`, `skip`) ; une vue
  intacte que seul le template a changée le suit (`overwrite`).
"""

from __future__ import annotations

import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Literal

from docflow.codecs.table_schema import yaml_io
from docflow.templates.bundle import TemplateView

ListViewDecision = Literal["overwrite", "keep", "restore", "skip"]
#: {slug de bloc: {slug de vue: décision}} — la réponse se donne vue par vue.
ListViewDecisions = dict[str, dict[str, ListViewDecision]]

PlanKind = Literal["deposit", "unchanged", "ask_overwrite", "ask_restore", "skipped_manual"]
ActionKind = Literal["deposited", "overwritten", "restored", "kept", "skipped", "none"]

#: Décisions admises par question ; la première est le défaut (API/MCP sans réponse).
_ALLOWED: dict[str, tuple[ListViewDecision, ...]] = {
    "ask_overwrite": ("keep", "overwrite"),
    "ask_restore": ("restore", "skip"),
}
#: Jeu de défauts appliqué aux questions sans réponse. `prudent` : la mise à jour
#: groupée ne pose aucune question et ne touche à aucune vue modifiée ou supprimée.
DecisionDefaults = Literal["standard", "prudent"]
_ACTION_OF: dict[ListViewDecision, ActionKind] = {
    "overwrite": "overwritten",
    "keep": "kept",
    "restore": "restored",
    "skip": "skipped",
}


class ListViewDecisionError(ValueError):
    """Réponse inadaptée à la situation d'une vue (422) : rien n'est écrit."""

    #: Phrase du refus, reprise telle quelle par le corps 422 (cf. `list_view_schemas`).
    summary = "décisions de vues refusées"

    def __init__(self, issues: list[str]) -> None:
        super().__init__(f"{self.summary} : " + " ; ".join(issues))
        self.issues = issues


class ListViewDecisionsRequiredError(ListViewDecisionError):
    """Les réponses ne couvrent plus exactement les questions du plan courant, alors
    que l'appelant exige qu'aucun défaut ne réponde à sa place (l'interface).

    Cas typique : la situation a changé entre le dry_run et l'import, et une question
    nouvelle est apparue. 422, rien n'est écrit. `unanswered` : questions sans aucune
    réponse ; `plan` : le plan courant, sans décision ni action (rien n'est appliqué),
    de quoi reposer les questions."""

    def __init__(
        self, refused: list[str], unanswered: list[PlanItem], plan: list[PlanItem]
    ) -> None:
        # Une réponse inadaptée reste le refus principal ; sinon, des questions manquent.
        self.summary = (
            ListViewDecisionError.summary if refused else "questions de vues sans réponse"
        )
        missing = [
            f"bloc '{i.block}', vue '{i.view}' : {i.plan}, réponse attendue"
            f" ({' ou '.join(_ALLOWED[i.plan])})"
            for i in unanswered
        ]
        super().__init__(refused + missing)
        self.unanswered = unanswered
        self.plan = plan


@dataclass(frozen=True)
class Trace:
    """Trace de dépôt (I4) d'une vue du template dans un bloc."""

    id: uuid.UUID
    document_ref: uuid.UUID | None
    deposited_hash: str


@dataclass
class PlanItem:
    """Une ligne du plan : un bloc × une vue, et ce qui lui est (ou serait) fait."""

    block: str
    view: str
    plan: PlanKind
    action: ActionKind = "none"
    decision: ListViewDecision | None = None
    document_id: uuid.UUID | None = None
    document_slug: str | None = None
    # Renseignés pour `ask_overwrite` : de quel côté vient la différence.
    locally_modified: bool | None = None
    template_changed: bool | None = None


def cited_types(view: TemplateView) -> set[str]:
    """Types cités par la vue : `levels[].in`, clés de `columns`, `filters[].type`."""
    body: Any = yaml_io.load(view.content) or {}
    found: set[str] = set()
    for level in body.get("levels") or []:
        if isinstance(level, dict):
            found.update(str(s) for s in level.get("in") or [])
    found.update(str(s) for s in (body.get("columns") or {}))
    for flt in body.get("filters") or []:
        if isinstance(flt, dict) and flt.get("type") is not None:
            found.add(str(flt["type"]))
    return found


def type_subtree(type_slug: str, parents: Mapping[str, str | None]) -> set[str]:
    """Le type et tous ses descendants, d'après la relation parent du workspace."""
    children: dict[str, list[str]] = {}
    for child, parent in parents.items():
        if parent is not None:
            children.setdefault(parent, []).append(child)
    seen = {type_slug}
    stack = [type_slug]
    while stack:
        for child in children.get(stack.pop(), []):
            if child not in seen:
                seen.add(child)
                stack.append(child)
    return seen


def targets(view_types: set[str], block_type: str, parents: Mapping[str, str | None]) -> bool:
    """I1 : une vue sans type cité va dans tous les blocs du template."""
    return view_types <= type_subtree(block_type, parents)


def classify(
    block: str,
    view: TemplateView,
    trace: Trace | None,
    current_hash: str | None,
    slug_taken: bool,
) -> PlanItem:
    """Table de décision du ticket. `slug_taken` : une vue faite main du bloc — sans
    trace de dépôt de ce template — porte le slug."""
    if trace is None:
        kind: PlanKind = "skipped_manual" if slug_taken else "deposit"
        return PlanItem(block=block, view=view.slug, plan=kind)
    if trace.document_ref is None:
        kind = "skipped_manual" if slug_taken else "ask_restore"
        return PlanItem(block=block, view=view.slug, plan=kind)
    item = PlanItem(block=block, view=view.slug, plan="unchanged", document_id=trace.document_ref)
    if current_hash != view.fingerprint:
        item.plan = "ask_overwrite"
        item.locally_modified = current_hash != trace.deposited_hash
        item.template_changed = view.fingerprint != trace.deposited_hash
    return item


def resolve_decisions(
    items: list[PlanItem],
    decisions: ListViewDecisions,
    *,
    require_explicit: bool = False,
    defaults: DecisionDefaults = "standard",
) -> None:
    """Pose sur chaque question la décision donnée, ou le défaut ; et l'action qui suit.

    Toutes les réponses inadaptées sont rapportées d'un coup (`ListViewDecisionError`),
    avant toute écriture. `require_explicit` : aucun défaut ne répond — une question
    sans réponse refuse aussi, avec les réponses inadaptées
    (`ListViewDecisionsRequiredError`, qui porte le plan courant). `defaults` : le
    jeu de défauts des questions sans réponse."""
    issues = _refused(items, decisions)
    if require_explicit:
        unanswered = [
            i for i in items if i.plan in _ALLOWED and i.view not in decisions.get(i.block, {})
        ]
        if issues or unanswered:
            raise ListViewDecisionsRequiredError(issues, unanswered, items)
    elif issues:
        raise ListViewDecisionError(issues)
    for item in items:
        if item.plan in _ALLOWED:
            fallback = _prudent(item) if defaults == "prudent" else _ALLOWED[item.plan][0]
            item.decision = decisions.get(item.block, {}).get(item.view, fallback)
            item.action = _ACTION_OF[item.decision]
        elif item.plan == "deposit":
            item.action = "deposited"


def _prudent(item: PlanItem) -> ListViewDecision:
    """Ne rien défaire de ce que l'utilisateur a fait : une vue supprimée n'est pas
    remise, une vue modifiée est gardée. Seule une vue intacte (`locally_modified`
    faux) suit le template ; un état inconnu se traite comme une modification."""
    if item.plan == "ask_restore":
        return "skip"
    return "overwrite" if item.locally_modified is False else "keep"


def _refused(items: list[PlanItem], decisions: ListViewDecisions) -> list[str]:
    """Réponses qui ne correspondent à aucune question posée, ou qui ne s'y appliquent pas."""
    by_key = {(i.block, i.view): i for i in items}
    issues: list[str] = []
    for block, answers in decisions.items():
        for view, decision in answers.items():
            item = by_key.get((block, view))
            if item is None:
                issues.append(f"bloc '{block}', vue '{view}' : aucune vue de ce template à décider")
            elif item.plan not in _ALLOWED:
                issues.append(
                    f"bloc '{block}', vue '{view}' : {item.plan}, aucune réponse attendue"
                )
            elif decision not in _ALLOWED[item.plan]:
                attendu = " ou ".join(_ALLOWED[item.plan])
                issues.append(
                    f"bloc '{block}', vue '{view}' : '{decision}' ne s'applique pas à"
                    f" {item.plan} (attendu : {attendu})"
                )
    return issues
