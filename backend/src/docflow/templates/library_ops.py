"""Bibliothèque serveur des templates : installer, mettre à jour, téléverser,
télécharger (T5, lot 2).

Chaque opération valide TOUT — YAML, héritage, vues — avant la première écriture,
puis écrit par `library_write` (préparation puis bascule par renommages). Les
refus sont des exceptions métier, traduites en HTTP par `library_http` : ce module
ne connaît pas le transport.
"""

from __future__ import annotations

import pathlib
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

import structlog

from docflow.templates import archive, catalog
from docflow.templates.bundle import load_bundle
from docflow.templates.envelope import (
    TemplateInputError,
    UncitedPolicy,
    checked_views,
    parse_template_text,
    require_template_slug,
    resolve_template,
    source_payload,
    stored_view_texts,
)
from docflow.templates.library_write import write_template_files
from docflow.templates.models import ResolvedType, Template

log = structlog.get_logger(__name__)

_YAML_SUFFIXES = (".yaml", ".yml")


class TemplateExistsError(ValueError):
    """Un template de ce slug est déjà installé (409) : création seule."""


class UnsupportedUploadError(ValueError):
    """Fichier ni `.yaml` ni `.zip` (415)."""


class UploadTooLargeError(ValueError):
    """Fichier téléversé au-delà de la borne d'une archive (413)."""


def max_upload_bytes() -> int:
    """Borne d'un fichier téléversé, `.yaml` ou `.zip` : celle d'une archive."""
    return archive.MAX_ARCHIVE_BYTES


@dataclass(frozen=True)
class Installed:
    template: Template
    resolved: list[ResolvedType]
    path: pathlib.Path
    warnings: list[str] = field(default_factory=list)


def create_template(
    templates_dir: pathlib.Path,
    yaml_text: str,
    views: Mapping[str, str] | None,
    *,
    uncited: UncitedPolicy = "refuse",
    layout_slug: str | None = None,
) -> Installed:
    """Installe un NOUVEAU template et ses vues ; `TemplateExistsError` si le slug l'est déjà.

    `layout_slug` : slug imposé par la disposition d'une archive (`<slug>.yaml`)."""
    template = parse_template_text(yaml_text)
    require_template_slug(template)
    if layout_slug is not None and layout_slug != template.template:
        raise TemplateInputError(
            f"le fichier racine de l'archive doit s'appeler {template.template}.yaml"
            f" (reçu : {layout_slug}.yaml)"
        )
    resolved = resolve_template(template)
    kept, warnings = checked_views(template, views or {}, uncited=uncited)
    _refuse_existing(templates_dir, template.template)
    write_template_files(templates_dir, template.template, yaml_text, kept)
    log.info(
        "template_installed_from_upload",
        template=template.template,
        version=template.version,
        list_views=len(kept),
    )
    return Installed(template, resolved, templates_dir / f"{template.template}.yaml", warnings)


def _refuse_existing(templates_dir: pathlib.Path, slug: str) -> None:
    # Création uniquement : ni un template de même slug (repéré par contenu), ni un
    # fichier de même nom ne doivent être écrasés en douce par un envoi.
    if any(tpl.template == slug for _, tpl in catalog.iter_templates(templates_dir)):
        raise TemplateExistsError(
            f"un template '{slug}' est déjà installé ; "
            "utiliser PUT /templates/{slug}/yaml pour le mettre à jour"
        )
    if (templates_dir / f"{slug}.yaml").exists():
        raise TemplateExistsError(f"un fichier de template '{slug}.yaml' existe déjà")


def update_template(
    templates_dir: pathlib.Path,
    template_slug: str,
    yaml_text: str,
    views: Mapping[str, str] | None,
) -> Installed:
    """Remplace un template installé. `views=None` : ses fichiers de vues restent
    tels quels, et doivent porter les vues que le nouveau YAML cite."""
    template = parse_template_text(yaml_text)
    if template.template != template_slug:
        raise TemplateInputError(
            f"le slug dans le YAML ({template.template!r}) "
            f"doit correspondre à celui de l'URL ({template_slug!r})"
        )
    yaml_file = catalog.find_template_file(template_slug, templates_dir)
    resolved = resolve_template(template)
    kept: dict[str, str] | None = None  # None : le dossier de vues n'est pas touché
    if views is None:
        checked_views(template, stored_view_texts(yaml_file, template), uncited="refuse")
    else:
        kept, _ = checked_views(template, views, uncited="refuse")
    write_template_files(templates_dir, template_slug, yaml_text, kept, yaml_name=yaml_file.name)
    log.info("template_updated", template=template_slug, version=template.version)
    return Installed(template, resolved, yaml_file)


def install_upload(templates_dir: pathlib.Path, filename: str, data: bytes) -> Installed:
    """Installe un template téléversé : `.yaml` seul, ou `.zip` en disposition canonique."""
    if len(data) > max_upload_bytes():
        raise UploadTooLargeError(f"fichier trop volumineux : {max_upload_bytes()} octets au plus")
    suffix = pathlib.PurePath(filename).suffix.lower()
    if suffix == ".zip":
        unpacked = archive.unpack_bundle(data)
        return create_template(
            templates_dir,
            unpacked.yaml_text,
            unpacked.views,
            uncited="warn",
            layout_slug=unpacked.template_slug,
        )
    if suffix not in _YAML_SUFFIXES:
        raise UnsupportedUploadError(
            f"fichier {filename!r} refusé : un template s'envoie en .yaml (sans vue) ou en .zip"
        )
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as e:
        raise TemplateInputError("fichier YAML illisible : encodage UTF-8 attendu") from e
    return create_template(templates_dir, text, None)


@dataclass(frozen=True)
class Download:
    content: bytes
    media_type: str
    filename: str


def download(templates_dir: pathlib.Path, template_slug: str) -> Download:
    """Le template tel qu'installé : `.zip` s'il cite des vues, `.yaml` seul sinon.

    Les vues sont validées comme à l'import : on ne distribue pas un template qui
    ne s'installerait pas (`TemplateViewError` nomme le fichier à corriger)."""
    yaml_file = catalog.find_template_file(template_slug, templates_dir)
    bundle = load_bundle(yaml_file)
    text = yaml_file.read_text(encoding="utf-8")
    slug = bundle.template.template
    if not bundle.template.list_views:
        return Download(text.encode("utf-8"), "application/yaml", f"{slug}.yaml")
    views = {s: bundle.views[s].content for s in bundle.template.list_views}
    return Download(archive.pack_bundle(slug, text, views), "application/zip", f"{slug}.zip")


def source(templates_dir: pathlib.Path, template_slug: str) -> dict[str, Any]:
    """Définition source d'un template installé : YAML tel quel et vues citées."""
    return source_payload(catalog.find_template_file(template_slug, templates_dir))
