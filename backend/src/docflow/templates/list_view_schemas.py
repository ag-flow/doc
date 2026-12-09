"""Contrat d'échange du dépôt de vues par un template (T5) — REST et MCP.

Entrée : `list_view_decisions` = {slug de bloc: {slug de vue: décision}}, décision
parmi `overwrite` | `keep` (vue différente) et `restore` | `skip` (vue supprimée).
Sortie : `list_view_plan`, une ligne par bloc × vue (cf. `ListViewPlanItemOut`).
Drapeau `require_list_view_decisions` : aucun défaut ne répond à la place de
l'appelant (cf. `REQUIRE_DECISIONS_DESCRIPTION`).
Les deux surfaces partagent ce module : un seul contrat, pas deux à tenir alignés.
"""

from __future__ import annotations

import uuid
from typing import Any

from pydantic import BaseModel, TypeAdapter

from docflow.templates.bundle import TemplateViewError
from docflow.templates.list_view_plan import (
    ActionKind,
    ListViewDecision,
    ListViewDecisionError,
    ListViewDecisions,
    ListViewDecisionsRequiredError,
    PlanItem,
    PlanKind,
)

#: Valide les décisions reçues par le MCP (le REST les valide par son DTO d'entrée).
DECISIONS_ADAPTER: TypeAdapter[ListViewDecisions] = TypeAdapter(ListViewDecisions)

#: Schéma JSON de `list_view_decisions`, pour la déclaration de l'outil MCP.
DECISIONS_JSON_SCHEMA: dict[str, Any] = {
    "type": "object",
    "description": (
        "Réponses vue par vue : {slug_de_bloc: {slug_de_vue: décision}}. Vue différente"
        " du template, modifiée dans le bloc ou changée dans le template (plan"
        " ask_overwrite) : 'overwrite' ou 'keep' (défaut keep). Vue supprimée (plan"
        " ask_restore) : 'restore' ou 'skip' (défaut restore). Une réponse à une vue"
        " sans question est refusée : lancer d'abord un dry_run."
    ),
    "additionalProperties": {
        "type": "object",
        "additionalProperties": {
            "type": "string",
            "enum": ["overwrite", "keep", "restore", "skip"],
        },
    },
}

#: Drapeau d'entrée `require_list_view_decisions` — description du champ REST et de
#: la propriété MCP : la même phrase, pour que les deux surfaces disent la même chose.
REQUIRE_DECISIONS_DESCRIPTION = (
    "Exige une réponse explicite à chaque question du plan (ask_overwrite, ask_restore) :"
    " aucun défaut ne répond à la place de l'appelant. Une question sans réponse, ou une"
    " réponse qui ne s'applique plus (la situation a changé depuis le dry_run), refuse"
    " l'import en 422 / invalid, sans rien écrire ; le refus porte message, issues,"
    " unanswered [{block, view, plan}] et list_view_plan (le plan courant, pour reposer"
    " les questions). Sans effet en dry_run. Défaut false : défauts keep / restore."
)

#: Schéma JSON du drapeau, pour la déclaration de l'outil MCP.
REQUIRE_DECISIONS_JSON_SCHEMA: dict[str, Any] = {
    "type": "boolean",
    "default": False,
    "description": REQUIRE_DECISIONS_DESCRIPTION,
}


class ListViewPlanItemOut(BaseModel):
    """Un bloc × une vue du template : la situation (`plan`) et ce qui est fait.

    `plan` : deposit (vue absente du bloc), unchanged (identique au template),
    ask_overwrite (différente — modifiée dans le bloc ou changée dans le template :
    question ; `locally_modified` et `template_changed` disent de quel côté),
    ask_restore (supprimée : question),
    skipped_manual (une vue faite main porte ce slug dans le bloc : intouchée).
    `action` : deposited, overwritten, restored, kept, skipped, none — appliquée,
    ou qui le serait en dry_run. `decision` : la réponse retenue (donnée ou défaut).
    """

    block: str
    view: str
    plan: PlanKind
    action: ActionKind
    decision: ListViewDecision | None = None
    document_id: uuid.UUID | None = None
    document_slug: str | None = None
    locally_modified: bool | None = None
    template_changed: bool | None = None


def plan_out(items: list[PlanItem]) -> list[ListViewPlanItemOut]:
    return [
        ListViewPlanItemOut(
            block=i.block,
            view=i.view,
            plan=i.plan,
            action=i.action,
            decision=i.decision,
            document_id=i.document_id,
            document_slug=i.document_slug,
            locally_modified=i.locally_modified,
            template_changed=i.template_changed,
        )
        for i in items
    ]


def plan_json(items: list[PlanItem]) -> list[dict[str, Any]]:
    return [o.model_dump(mode="json") for o in plan_out(items)]


def view_error_detail(exc: TemplateViewError) -> dict[str, Any]:
    """Corps d'un refus pour vue absente ou invalide : le fichier à corriger."""
    return {"message": str(exc), "file": exc.file, "issues": exc.issues}


def decision_error_fields(exc: ListViewDecisionError) -> dict[str, Any]:
    """Ce qu'un refus de décisions porte en plus de son message (`error_detail` MCP).

    `issues` toujours ; sous `require_list_view_decisions`, aussi les questions sans
    réponse (`unanswered`) et le plan courant (`list_view_plan`, rien d'appliqué)."""
    fields: dict[str, Any] = {"issues": exc.issues}
    if isinstance(exc, ListViewDecisionsRequiredError):
        fields["unanswered"] = [
            {"block": i.block, "view": i.view, "plan": i.plan} for i in exc.unanswered
        ]
        fields["list_view_plan"] = plan_json(exc.plan)
    return fields


def decision_error_detail(exc: ListViewDecisionError) -> dict[str, Any]:
    """Corps d'un refus 422 de décisions : `{message, issues}`, enrichi sous exigence."""
    return {"message": exc.summary, **decision_error_fields(exc)}
