"""Écriture d'un template et de ses vues dans la bibliothèque serveur (T5).

Disposition écrite : `<slug>.yaml` et `<slug>.views/<vue>.yaml`, le dossier de
vues reflétant EXACTEMENT les vues citées (un ancien fichier orphelin disparaît,
un template sans vue n'a plus de dossier).

Tout est d'abord écrit dans un dossier de préparation caché, à côté de la cible :
une erreur disque à ce stade ne touche pas la bibliothèque. Vient ensuite la
bascule, faite de renommages dans le même système de fichiers ; si elle échoue,
l'ancien dossier de vues est remis en place.
"""

from __future__ import annotations

import os
import pathlib
import shutil
import tempfile
from collections.abc import Mapping

from docflow.db.helpers import validate_slug
from docflow.templates.bundle import VIEWS_DIR_SUFFIX


def write_template_files(
    templates_dir: pathlib.Path,
    template_slug: str,
    yaml_text: str,
    views: Mapping[str, str],
) -> None:
    """Écrit (ou remplace) le template et ses vues. Slugs revalidés avant tout chemin."""
    validate_slug(template_slug, "slug de template")
    for view_slug in views:
        validate_slug(view_slug, "slug de vue")
    templates_dir.mkdir(parents=True, exist_ok=True)
    staging = pathlib.Path(tempfile.mkdtemp(prefix=f".{template_slug}.staging-", dir=templates_dir))
    try:
        _stage(staging, template_slug, yaml_text, views)
        _swap(staging, templates_dir, template_slug, bool(views))
    finally:
        shutil.rmtree(staging, ignore_errors=True)


def _stage(
    staging: pathlib.Path, template_slug: str, yaml_text: str, views: Mapping[str, str]
) -> None:
    (staging / f"{template_slug}.yaml").write_text(yaml_text, encoding="utf-8")
    if not views:
        return
    views_dir = staging / f"{template_slug}{VIEWS_DIR_SUFFIX}"
    views_dir.mkdir()
    for view_slug, text in views.items():
        (views_dir / f"{view_slug}.yaml").write_text(text, encoding="utf-8")


def _swap(
    staging: pathlib.Path, templates_dir: pathlib.Path, template_slug: str, has_views: bool
) -> None:
    target_views = templates_dir / f"{template_slug}{VIEWS_DIR_SUFFIX}"
    previous = staging / "previous.views"
    if target_views.exists():
        target_views.rename(previous)
    try:
        if has_views:
            (staging / target_views.name).rename(target_views)
        os.replace(staging / f"{template_slug}.yaml", templates_dir / f"{template_slug}.yaml")
    except OSError:
        # Bascule ratée : l'ancienne version des vues reprend sa place.
        if target_views.exists() and previous.exists():
            shutil.rmtree(target_views)
        if previous.exists():
            previous.rename(target_views)
        raise
