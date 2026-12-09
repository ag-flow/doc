"""Ce qu'on dit d'une entrée de la mise à jour groupée : raison d'un échec, ou ce que
la mise à jour a fait (ajouts, vues laissées telles quelles par la règle prudente).
"""

from __future__ import annotations

from typing import Any

import structlog

from docflow.templates.bulk_update_schemas import TemplateUpdateItem, UntouchedView
from docflow.templates.bundle import TemplateViewError
from docflow.templates.importer import (
    ConcurrentImportError,
    ImportConflictError,
    ImportReport,
    MissingTemplateDependencyError,
    UnresolvedTargetTypeError,
    VersionConflictError,
)
from docflow.templates.inheritance import InheritanceCycleError
from docflow.templates.list_view_plan import ListViewDecisionError

log = structlog.get_logger(__name__)

#: Refus attendus de l'import : leur message s'adresse déjà à l'utilisateur.
_TOLD = (
    ConcurrentImportError,
    InheritanceCycleError,
    ListViewDecisionError,
    MissingTemplateDependencyError,
    TemplateViewError,
    UnresolvedTargetTypeError,
    VersionConflictError,
)

REMOVED = "template retiré de la bibliothèque"
UNEXPECTED = "erreur inattendue (détail dans les journaux)"


def failure_reason(error: Exception | None, item: TemplateUpdateItem) -> str:
    """Raison lisible d'une entrée qui n'a pas pu être mise à jour.

    Une erreur imprévue est journalisée avec sa pile et rendue sous une forme
    générique : un défaut de code ne doit ni arrêter les autres entrées ni
    exposer son détail interne."""
    if error is None:
        return REMOVED
    if isinstance(error, ImportConflictError):
        return "conflits bloquants : " + " ; ".join(
            f"{c.path} : {c.detail}" for c in error.diff.conflicts
        )
    if isinstance(error, _TOLD):
        return str(error)
    log.error(
        "template_bulk_update_unexpected",
        workspace=item.workspace,
        template=item.template,
        exc_info=error,
    )
    return UNEXPECTED


def success_fields(report: ImportReport) -> dict[str, Any]:
    """Ajouts, modifications douces, et vues laissées telles quelles."""
    untouched = [
        UntouchedView(
            block=i.block,
            view=i.view,
            situation="modified" if i.plan == "ask_overwrite" else "deleted",
        )
        for i in report.list_view_plan
        if i.action in ("kept", "skipped")
    ]
    return {
        "adds": len(report.diff.adds),
        "soft_updates": len(report.diff.soft_updates),
        "untouched_views": untouched,
    }
