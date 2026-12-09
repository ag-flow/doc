"""Un template soumis ou relu sous forme de texte : son YAML et ses vues (T5, lot 2).

Les surfaces texte portent les vues dans une enveloppe `views: {<vue>: <yaml>}` à
côté du YAML natif. Ce module valide ce qui arrive — le YAML, l'héritage, puis la
cohérence `list_views` ↔ vues fournies et la forme de chaque vue — AVANT toute
écriture, et rend ce qui part : la définition source et l'export JSON.

Une vue fournie et non citée est refusée sur les surfaces JSON (une clé inconnue
d'un corps est refusée, jamais ignorée en silence) ; dans une archive, elle est
ignorée avec un avertissement, comme un fichier non cité au chargement disque.
"""

from __future__ import annotations

import pathlib
from collections.abc import Mapping
from typing import Any, Literal

import structlog
import yaml

from docflow.documents.slug import validate_document_slug
from docflow.templates.bundle import (
    TemplateBundle,
    TemplateView,
    library_views_dir,
    parse_view,
    require_views,
    view_file,
    views_dir,
)
from docflow.templates.inheritance import resolve
from docflow.templates.models import ResolvedType, Template, validate_view_slug

log = structlog.get_logger(__name__)

#: Sort d'une vue fournie que `list_views` ne cite pas.
UncitedPolicy = Literal["refuse", "warn"]


class TemplateInputError(ValueError):
    """Template soumis refusé (422) ; le message dit quoi corriger."""


def parse_template_text(yaml_text: str) -> Template:
    """YAML natif → `Template` ; `TemplateInputError` s'il est illisible ou invalide."""
    try:
        return Template.model_validate(yaml.safe_load(yaml_text))
    except Exception as e:  # YAML illisible ou modèle refusé : même réponse
        raise TemplateInputError(f"YAML invalide : {e}") from e


def resolve_template(template: Template) -> list[ResolvedType]:
    """Héritage résolu ; `TemplateInputError` s'il est incohérent (cycle, parent absent)."""
    try:
        return resolve(template)
    except Exception as e:
        raise TemplateInputError(f"héritage non résolvable : {e}") from e


def require_template_slug(template: Template) -> None:
    """Un template installé nomme un fichier : même règle que la galerie (et que
    les slugs de documents), validée AVANT tout chemin."""
    try:
        validate_document_slug(template.template, "slug de template")
    except ValueError as e:
        raise TemplateInputError(str(e)) from e


def checked_views(
    template: Template, texts: Mapping[str, str], *, uncited: UncitedPolicy
) -> tuple[dict[str, str], list[str]]:
    """Vues fournies avec un template, validées : (vues citées à écrire, avertissements).

    Chaque clé est un slug de vue validé avant tout usage ; une vue citée absente
    ou invalide lève `TemplateViewError` en nommant son fichier."""
    for slug in texts:
        try:
            validate_view_slug(slug)
        except ValueError as e:
            raise TemplateInputError(f"views : {e}") from e
    warnings = _uncited(template, texts, uncited)
    parsed: dict[str, TemplateView] = {
        slug: parse_view(template.template, slug, texts[slug])
        for slug in template.list_views
        if slug in texts
    }
    require_views(template, parsed)
    return {slug: texts[slug] for slug in template.list_views}, warnings


def _uncited(template: Template, texts: Mapping[str, str], policy: UncitedPolicy) -> list[str]:
    extra = sorted(set(texts) - set(template.list_views))
    if extra and policy == "refuse":
        raise TemplateInputError(
            f"views : vue(s) non citée(s) par list_views : {', '.join(extra)} — citez-les"
            " dans list_views ou retirez-les de views"
        )
    warnings: list[str] = []
    for slug in extra:
        file = view_file(template.template, slug)
        log.warning("template_list_view_file_not_cited", template=template.template, file=file)
        warnings.append(f"{file} : vue non citée par list_views, ignorée")
    return warnings


def stored_view_texts(yaml_path: pathlib.Path, template: Template) -> dict[str, str]:
    """Textes des vues citées présentes à côté du YAML, sans validation ni refus."""
    directory = views_dir(yaml_path, template.template)
    texts: dict[str, str] = {}
    for slug in template.list_views:
        path = directory / f"{slug}.yaml"
        if path.is_file():
            texts[slug] = path.read_text(encoding="utf-8")
    return texts


def stored_view_slugs(library: pathlib.Path, template_slug: str) -> list[str]:
    """Vues présentes dans le dossier de vues d'un template, citées ou non.

    Le slug du template est validé avant de bâtir le chemin (`TemplateViewError`
    sinon) ; chaque nom de fichier l'est comme slug de vue avant d'être retenu — un
    fichier dont le nom ne peut être un slug de vue n'est pas une vue."""
    directory = library_views_dir(library, template_slug)
    if not directory.is_dir():
        return []
    slugs: list[str] = []
    for path in sorted(directory.glob("*.yaml")):
        try:
            validate_view_slug(path.stem)
        except ValueError:
            continue
        slugs.append(path.stem)
    return slugs


def source_payload(yaml_path: pathlib.Path) -> dict[str, Any]:
    """Définition source : le YAML tel quel et les vues citées présentes."""
    text = yaml_path.read_text(encoding="utf-8")
    template = parse_template_text(text)
    return {
        "template": template.template,
        "yaml_content": text,
        "views": stored_view_texts(yaml_path, template),
    }


def export_payload(bundle: TemplateBundle, resolved: list[ResolvedType]) -> dict[str, Any]:
    """Export APLATI (héritage résolu) d'un template et de ses vues — REST et MCP."""
    tpl = bundle.template
    return {
        "template": tpl.template,
        "label": tpl.label,
        "version": tpl.version,
        # Sans elles, l'export perd silencieusement des conditions d'importabilité :
        # les templates requis, et les vues que le template cite (leur contenu).
        "requires": tpl.requires,
        "list_views": tpl.list_views,
        "views": {slug: bundle.views[slug].content for slug in tpl.list_views},
        "functional_types": [r.model_dump(mode="json") for r in resolved],
    }
