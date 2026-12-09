"""Contrat d'échange du dépôt de vues par un template (T5) — REST et MCP.

Entrée : `list_view_decisions` = {slug de bloc: {slug de vue: décision}}, décision
parmi `overwrite` | `keep` (vue différente) et `restore` | `skip` (vue supprimée).
Sortie : `list_view_plan`, une ligne par bloc × vue (cf. `ListViewPlanItemOut`).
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
    PlanItem,
    PlanKind,
)

#: Valide les décisions reçues par le MCP (le REST les valide par son DTO d'entrée).
DECISIONS_ADAPTER: TypeAdapter[ListViewDecisions] = TypeAdapter(ListViewDecisions)

#: Schéma JSON de `list_view_decisions`, pour la déclaration de l'outil MCP.
DECISIONS_JSON_SCHEMA: dict[str, Any] = {
    "type": "object",
    "description": (
        "Réponses vue par vue : {slug_de_bloc: {slug_de_vue: décision}}. Vue modifiée"
        " dans le bloc (plan ask_overwrite) : 'overwrite' ou 'keep' (défaut keep). Vue"
        " supprimée (plan ask_restore) : 'restore' ou 'skip' (défaut restore). Une"
        " réponse à une vue sans question est refusée : lancer d'abord un dry_run."
    ),
    "additionalProperties": {
        "type": "object",
        "additionalProperties": {
            "type": "string",
            "enum": ["overwrite", "keep", "restore", "skip"],
        },
    },
}


class ListViewPlanItemOut(BaseModel):
    """Un bloc × une vue du template : la situation (`plan`) et ce qui est fait.

    `plan` : deposit (vue absente du bloc), unchanged (identique au template),
    ask_overwrite (différente : question), ask_restore (supprimée : question),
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


def decision_error_detail(exc: ListViewDecisionError) -> dict[str, Any]:
    return {"message": "décisions de vues refusées", "issues": exc.issues}
