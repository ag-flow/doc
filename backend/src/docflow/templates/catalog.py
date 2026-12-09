"""Catalogue des templates globaux (fichiers YAML du dépôt).

Point d'accès UNIQUE pour retrouver un Template par son slug, partagé par la
surface MCP, le service et le routeur — au lieu d'un scan dupliqué par transport.
Un template s'y lit avec ses vues de liste (`find_bundle`, T5).
"""

from __future__ import annotations

import pathlib
from collections.abc import Iterator

import structlog
import yaml

from docflow.templates.bundle import TemplateBundle, load_bundle
from docflow.templates.models import Template

log = structlog.get_logger(__name__)

# <repo>/templates — même emplacement que le routeur REST.
TEMPLATES_DIR = pathlib.Path(__file__).parent.parent.parent.parent / "templates"


class TemplateNotFoundError(ValueError):
    """Aucun template de ce slug dans la bibliothèque (→ 404)."""


def iter_templates(
    directory: pathlib.Path | None = None,
) -> Iterator[tuple[pathlib.Path, Template]]:
    """Chaque template lisible et valide du répertoire, avec son fichier.

    `directory` : bibliothèque à lire, le répertoire global par défaut (le routeur
    REST passe la sienne). Un fichier illisible ou invalide est ignoré
    (journalisé) : un template cassé ne doit pas masquer les autres."""
    library = TEMPLATES_DIR if directory is None else directory
    if not library.exists():
        return
    for yaml_file in sorted(library.glob("*.yaml")):
        try:
            with yaml_file.open() as f:
                tpl = Template.model_validate(yaml.safe_load(f))
        except Exception:
            log.warning("template_load_error", file=yaml_file.name, exc_info=True)
            continue
        yield yaml_file, tpl


def find_template_file(template_slug: str, directory: pathlib.Path | None = None) -> pathlib.Path:
    """Fichier du template portant ce slug ; `TemplateNotFoundError` si aucun (→ 404)."""
    for yaml_file, tpl in iter_templates(directory):
        if tpl.template == template_slug:
            return yaml_file
    raise TemplateNotFoundError(f"template '{template_slug}' introuvable")


def find_template(template_slug: str) -> Template:
    """Charge le Template portant ce slug depuis le répertoire global.

    Lève `ValueError` si aucun ne correspond (fichier absent, illisible ou slug
    inconnu) — l'appelant le traduit en 404."""
    for _, tpl in iter_templates():
        if tpl.template == template_slug:
            return tpl
    raise TemplateNotFoundError(f"template '{template_slug}' introuvable")


def find_bundle(template_slug: str) -> TemplateBundle:
    """Template ET ses vues de liste : ce qu'un import doit recevoir.

    `ValueError` si le template est introuvable ; `TemplateViewError` (qui en
    hérite) si une vue citée manque ou est invalide — à traduire en refus motivé,
    pas en « introuvable »."""
    return load_bundle(find_template_file(template_slug))


def templates_providing_type(type_slug: str) -> list[str]:
    """Templates du catalogue qui DÉCLARENT ce type fonctionnel.

    Sert uniquement à enrichir un message d'erreur : un `target_type` qui ne
    résout pas est presque toujours un type appartenant à un autre template. Sans
    cette réponse, l'utilisateur lit un slug de type et doit deviner d'où il
    vient — c'est exactement le diagnostic qui a coûté une session entière.

    Scan du répertoire : acceptable ici, on n'y passe que sur le chemin d'erreur.
    """
    return [
        tpl.template
        for _, tpl in iter_templates()
        if any(t.slug == type_slug for t in tpl.functional_types)
    ]
