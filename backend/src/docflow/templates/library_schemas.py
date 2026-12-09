"""Contrat d'échange de la bibliothèque de templates (REST) — T5, lot 2.

Enveloppe texte : `yaml_content` (le template natif, héritage non résolu) et, à
côté, `views` = {slug de vue: YAML de la vue}. Même forme en entrée (`POST
/templates`, `PUT /templates/{slug}/yaml`), en lecture (`GET
/templates/{slug}/source`, outil MCP `get_template_yaml`) et dans l'export JSON :
un seul contrat, pas quatre à tenir alignés.
"""

from __future__ import annotations

from pydantic import BaseModel, Field

from docflow.templates.models import ResolvedType, Template


class TemplateInfo(BaseModel):
    template: str
    label: str
    version: int
    path: str
    concrete_types: int
    type_slugs: list[str]
    # Blocs utilisateurs (tous workspaces) portés par les types de ce template.
    blocks_count: int = 0
    # Vues de liste citées par le template (T5), dans l'ordre de `list_views`.
    list_views: list[str] = Field(default_factory=list)


class TemplateYamlBody(BaseModel):
    """Mise à jour d'un template (`PUT /templates/{slug}/yaml`)."""

    model_config = {"extra": "forbid"}

    yaml_content: str
    # Absente : les fichiers de vues restent tels quels (ils doivent porter les
    # vues que le YAML cite). Présente : le dossier de vues devient EXACTEMENT ce
    # qui est fourni — `{}` le retire.
    views: dict[str, str] | None = None


class TemplateUploadIn(BaseModel):
    """Création d'un template (`POST /templates`), avec ses vues s'il en cite."""

    model_config = {"extra": "forbid"}

    yaml_content: str
    views: dict[str, str] | None = None


class TemplateSourceOut(BaseModel):
    """Définition source d'un template : le YAML tel quel et les vues qu'il cite
    présentes dans la bibliothèque (lecture tolérante, pour pouvoir réparer)."""

    template: str
    yaml_content: str
    views: dict[str, str]


class TemplateUploadOut(TemplateInfo):
    """Template installé par téléversement de fichier."""

    # Fichiers de l'archive ignorés (vue non citée par `list_views`), un par ligne.
    warnings: list[str] = Field(default_factory=list)


def template_info(tpl: Template, resolved: list[ResolvedType], path: str) -> TemplateInfo:
    return TemplateInfo(
        template=tpl.template,
        label=tpl.label,
        version=tpl.version,
        path=path,
        concrete_types=len(resolved),
        type_slugs=[r.slug for r in resolved],
        list_views=list(tpl.list_views),
    )
