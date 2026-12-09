"""Un template et ses vues de liste : chargement et validation de forme (T5).

Disposition au repos (galerie, bibliothèque serveur) : `<template>.yaml` et, à
côté, le dossier `<template>.views/` qui porte un fichier `<vue>.yaml` par slug
cité dans `list_views`. Grammaire des vues : celle du codec `list-view` (T1).

Ce module ne connaît aucun workspace : il valide la FORME (`validate_structure`).
Les renvois aux types et propriétés se valident à l'import, contre le workspace
(`list_view_deposit`). Tout refus nomme le fichier à corriger — c'est le seul
message dont l'auteur du template puisse faire quelque chose.
"""

from __future__ import annotations

import hashlib
import json
import pathlib
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

import structlog
import yaml

from docflow.codecs.list_view.validate import validate_structure
from docflow.codecs.table_schema import yaml_io
from docflow.db.helpers import validate_slug
from docflow.templates.models import Template, validate_view_slug

log = structlog.get_logger(__name__)

VIEWS_DIR_SUFFIX = ".views"


class TemplateViewError(ValueError):
    """Vue d'un template absente ou invalide : le template entier est refusé.

    `file` nomme le fichier à corriger (relatif à la bibliothèque), `issues` les
    erreurs de détail, une par ligne lisible.
    """

    def __init__(
        self, message: str, *, file: str | None = None, issues: list[str] | None = None
    ) -> None:
        super().__init__(message)
        self.file = file
        self.issues = issues or []


@dataclass(frozen=True)
class TemplateView:
    """Une vue citée par un template, prête à déposer."""

    slug: str
    content: str  # texte du fichier, déposé tel quel
    name: str  # titre du document déposé
    fingerprint: str  # empreinte I6, comparée à celle de la vue dans le bloc


@dataclass(frozen=True)
class TemplateBundle:
    template: Template
    views: Mapping[str, TemplateView]


def view_file(template_slug: str, view_slug: str) -> str:
    """Chemin d'une vue relatif à la bibliothèque, tel qu'on le cite à l'auteur."""
    return f"{template_slug}{VIEWS_DIR_SUFFIX}/{view_slug}.yaml"


def fingerprint_of(view: Any) -> str:
    """Empreinte I6 d'une vue déjà désérialisée : indépendante de la mise en forme."""
    canonical = json.dumps(
        view, sort_keys=True, ensure_ascii=False, separators=(",", ":"), default=str
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def view_fingerprint(content: str | None) -> str:
    """Empreinte I6 d'un texte de vue. Un texte illisible a l'empreinte de ses octets :
    il ne peut alors égaler aucune vue lisible, ce qui est le résultat voulu."""
    try:
        parsed = yaml_io.load(content)
    except yaml_io.YamlSyntaxError:
        parsed = {"unparseable": content}
    return fingerprint_of(parsed)


def parse_view(template_slug: str, view_slug: str, content: str) -> TemplateView:
    """Valide la forme d'une vue et la rend déposable ; `TemplateViewError` sinon."""
    try:
        validate_view_slug(view_slug)
    except ValueError as exc:
        raise TemplateViewError(f"template '{template_slug}' : {exc}") from exc
    file = view_file(template_slug, view_slug)
    try:
        parsed = yaml_io.load(content)
    except yaml_io.YamlSyntaxError as exc:
        raise TemplateViewError(
            f"vue '{view_slug}' : YAML illisible dans {file} — corrigez ce fichier",
            file=file,
            issues=[exc.detail],
        ) from exc
    errors = validate_structure(parsed)
    if errors:
        issues = [f"{e.path or '(racine)'} : {e.message}" for e in errors]
        raise TemplateViewError(
            f"vue '{view_slug}' invalide dans {file} — corrigez ce fichier : " + " ; ".join(issues),
            file=file,
            issues=issues,
        )
    return TemplateView(
        slug=view_slug,
        content=content,
        name=str(parsed["name"]).strip(),
        fingerprint=fingerprint_of(parsed),
    )


def _missing(template: Template, slug: str) -> TemplateViewError:
    file = view_file(template.template, slug)
    return TemplateViewError(
        f"vue '{slug}' citée par list_views mais absente : {file} — ajoutez ce"
        f" fichier ou retirez '{slug}' de list_views",
        file=file,
    )


def require_views(template: Template, views: Mapping[str, TemplateView]) -> None:
    """Refuse un template dont une vue citée n'a pas été fournie avec lui."""
    for slug in template.list_views:
        if slug not in views:
            raise _missing(template, slug)


def library_views_dir(library: pathlib.Path, template_slug: str) -> pathlib.Path:
    """Dossier des vues d'un template dans une bibliothèque. Le slug est validé
    AVANT de bâtir le chemin."""
    try:
        validate_slug(template_slug, "slug de template")
    except ValueError as exc:
        raise TemplateViewError(str(exc)) from exc
    return library / f"{template_slug}{VIEWS_DIR_SUFFIX}"


def views_dir(yaml_path: pathlib.Path, template_slug: str) -> pathlib.Path:
    """Dossier des vues d'un template, à côté de son YAML."""
    return library_views_dir(yaml_path.parent, template_slug)


def load_bundle(yaml_path: pathlib.Path) -> TemplateBundle:
    """Charge un template et les vues qu'il cite ; refus net si l'une manque ou est
    invalide. Un fichier présent mais non cité est ignoré, avec un avertissement."""
    template = Template.model_validate(yaml.safe_load(yaml_path.read_text(encoding="utf-8")))
    if not template.list_views:
        _warn_uncited(yaml_path, template)
        return TemplateBundle(template=template, views={})
    directory = views_dir(yaml_path, template.template)
    views: dict[str, TemplateView] = {}
    for slug in template.list_views:
        path = directory / f"{slug}.yaml"
        if not path.is_file():
            raise _missing(template, slug)
        views[slug] = parse_view(template.template, slug, path.read_text(encoding="utf-8"))
    _warn_uncited(yaml_path, template)
    return TemplateBundle(template=template, views=views)


def _warn_uncited(yaml_path: pathlib.Path, template: Template) -> None:
    try:
        directory = views_dir(yaml_path, template.template)
    except TemplateViewError:
        return  # slug inutilisable comme chemin : aucun dossier à inspecter
    if not directory.is_dir():
        return
    cited = set(template.list_views)
    for path in sorted(directory.glob("*.yaml")):
        if path.stem not in cited:
            log.warning(
                "template_list_view_file_not_cited",
                template=template.template,
                file=view_file(template.template, path.stem),
            )
