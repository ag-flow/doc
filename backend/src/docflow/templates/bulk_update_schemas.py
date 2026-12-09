"""Formes d'échange de la mise à jour groupée des templates (REST et MCP).

Une entrée = un couple (workspace, template) et son changement de version. Le
même résultat sert à l'aperçu (`ready` / `blocked`) et à l'exécution
(`updated` / `skipped` / `failed`).
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

from docflow.db.helpers import validate_slug

#: Plafond d'une liste confirmée : bien au-delà d'un usage réel, il borne le travail
#: qu'une seule requête peut demander.
MAX_ITEMS = 1000

UpdateStatus = Literal["ready", "blocked", "updated", "skipped", "failed"]


class TemplateUpdateItem(BaseModel):
    """Mise à jour candidate : la bibliothèque porte une version plus récente."""

    workspace: str
    workspace_label: str
    template: str
    template_label: str
    from_version: int
    to_version: int


class UntouchedView(BaseModel):
    """Vue de liste laissée telle quelle par la règle prudente."""

    block: str
    view: str
    #: `modified` : modifiée dans le bloc, gardée ; `deleted` : supprimée, pas remise.
    situation: Literal["modified", "deleted"]


class TemplateUpdateResult(BaseModel):
    """Ce que l'aperçu annonce, ou ce que l'exécution a fait, pour une entrée.

    Les libellés manquent (None) pour une entrée ignorée hors du périmètre de
    l'utilisateur : ne pas révéler ce qu'il ne peut pas voir."""

    workspace: str
    workspace_label: str | None
    template: str
    template_label: str | None
    from_version: int
    to_version: int
    status: UpdateStatus
    reason: str | None = None
    adds: int = 0
    soft_updates: int = 0
    untouched_views: list[UntouchedView] = Field(default_factory=list)


class TemplateUpdateRef(BaseModel):
    """Une entrée confirmée de l'aperçu, telle que l'interface la renvoie."""

    model_config = {"extra": "forbid"}

    workspace: str
    template: str
    from_version: int = Field(ge=1)
    to_version: int = Field(ge=1)

    @field_validator("workspace", "template")
    @classmethod
    def _slug(cls, v: str) -> str:
        return validate_slug(v, "slug")

    @model_validator(mode="after")
    def _newer(self) -> TemplateUpdateRef:
        if self.to_version <= self.from_version:
            raise ValueError("to_version doit être supérieure à from_version")
        return self


class TemplateUpdateApplyIn(BaseModel):
    """Liste confirmée : rien d'autre n'est mis à jour."""

    model_config = {"extra": "forbid"}

    items: list[TemplateUpdateRef] = Field(max_length=MAX_ITEMS)

    @model_validator(mode="after")
    def _distinct(self) -> TemplateUpdateApplyIn:
        keys = [(i.workspace, i.template) for i in self.items]
        if len(keys) != len(set(keys)):
            raise ValueError("une même mise à jour (workspace, template) figure deux fois")
        return self
