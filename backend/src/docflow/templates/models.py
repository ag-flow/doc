from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

from docflow.db.helpers import validate_slug
from docflow.documents.slug import SUFFIXABLE_BASE_MAX, validate_document_slug


def validate_view_slug(value: str, field: str = "slug de vue") -> str:
    """Slug d'une vue de liste déposée par un template.

    Il devient le slug d'un document RACINE, suffixé `-N` s'il est pris ailleurs
    dans le workspace : règle des slugs de documents, bornée à la base suffixable
    pour que `<slug>-<n>` la respecte encore. Validé AVANT tout usage en chemin."""
    return validate_document_slug(value, field, max_length=SUFFIXABLE_BASE_MAX)


class ConstraintDef(BaseModel):
    model_config = {"extra": "forbid"}

    kind: str
    value: str
    message: str | None = None


class AllowedValueDef(BaseModel):
    model_config = {"extra": "forbid"}

    slug: str
    label: str
    position: int = 0
    color: str | None = None

    @field_validator("slug")
    @classmethod
    def _slug_valid(cls, v: str) -> str:
        return validate_slug(v, "slug")


class PropDef(BaseModel):
    model_config = {"extra": "forbid"}

    slug: str
    label: str
    type: Literal["text", "int", "restricted_list", "date", "bool", "url", "float", "reference"]
    required: bool = False
    default: str | None = None
    # Comportement serveur (réservé au type 'date') : auto_now = date courante
    # à chaque enregistrement du document ; auto_now_create = à la création.
    behavior: Literal["auto_now", "auto_now_create"] | None = None
    constraints: list[ConstraintDef] = Field(default_factory=list)
    allowed_values: list[AllowedValueDef] = Field(default_factory=list)
    # reference-type fields (spec MREL)
    target_type: str | None = None
    max_occurrences: int | None = None

    @field_validator("slug")
    @classmethod
    def _slug_valid(cls, v: str) -> str:
        return validate_slug(v, "slug")

    @model_validator(mode="after")
    def _behavior_date_only(self) -> PropDef:
        if self.behavior is not None and self.type != "date":
            raise ValueError("behavior est réservé aux propriétés de type 'date'")
        return self


class TypeDef(BaseModel):
    model_config = {"extra": "forbid"}

    slug: str
    label: str | None = None
    abstract: bool = False
    inherit: str | None = None
    parent: str | None = None
    properties: list[PropDef] = Field(default_factory=list)
    content_template: str | None = None  # spec MEXP

    @field_validator("slug")
    @classmethod
    def _slug_valid(cls, v: str) -> str:
        return validate_slug(v, "slug")


class Template(BaseModel):
    model_config = {"extra": "forbid"}

    version: int
    template: str
    label: str
    # Templates dont celui-ci a besoin pour s'importer : leurs types sont cibles
    # de propriétés `reference` déclarées ici. La dépendance ne s'installe PAS
    # toute seule — elle se déclare pour que le refus nomme ce qui manque, au
    # lieu de rendre un slug de type que personne ne sait rattacher.
    requires: list[str] = Field(default_factory=list)
    # Vues de liste déposées par le template (T5) : slugs seuls, le contenu vit
    # dans `<template>.views/<slug>.yaml` à côté du YAML (cf. `bundle`). Absente
    # = aucune vue = comportement d'avant T5.
    list_views: list[str] = Field(default_factory=list)
    functional_types: list[TypeDef]

    @field_validator("requires")
    @classmethod
    def _requires_valid(cls, v: list[str]) -> list[str]:
        return [validate_slug(s, "requires") for s in v]

    @field_validator("list_views")
    @classmethod
    def _list_views_valid(cls, v: list[str]) -> list[str]:
        # Validé ici, AVANT tout usage : chaque slug devient un nom de fichier,
        # puis le slug d'un document racine (règle des documents).
        slugs = [validate_view_slug(s, "list_views") for s in v]
        doubles = sorted({s for s in slugs if slugs.count(s) > 1})
        if doubles:
            raise ValueError(f"list_views : slug(s) en double : {', '.join(doubles)}")
        return slugs


# ── Resolved (post-inheritance, concrete only) ─────────────────────────────


class ResolvedType(BaseModel):
    """Type concret après résolution de l'héritage — prêt pour le diff/import."""

    slug: str
    label: str
    parent: str | None
    properties: list[PropDef]
    content_template: str | None = None
