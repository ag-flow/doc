"""Écriture d'un template et de ses vues dans la bibliothèque serveur (T5).

Disposition écrite : `<slug>.yaml` et `<slug>.views/<vue>.yaml`, le dossier de
vues reflétant EXACTEMENT les vues fournies (un ancien fichier orphelin disparaît,
un template sans vue n'a plus de dossier) — sauf `views=None`, où il reste tel quel.

Tout est d'abord écrit dans un dossier de préparation caché, à côté de la cible :
une erreur disque à ce stade ne touche pas la bibliothèque. Vient ensuite la
bascule, faite de renommages dans le même système de fichiers ; si elle échoue,
l'ancien dossier de vues est remis en place. La suppression suit le même principe :
le dossier de vues est écarté d'abord, et revient si le YAML ne peut être supprimé.
"""

from __future__ import annotations

import os
import pathlib
import shutil
import tempfile
from collections.abc import Mapping

from docflow.db.helpers import validate_slug
from docflow.templates.bundle import VIEWS_DIR_SUFFIX
from docflow.templates.models import validate_view_slug


def write_template_files(
    templates_dir: pathlib.Path,
    template_slug: str,
    yaml_text: str,
    views: Mapping[str, str] | None,
    *,
    yaml_name: str | None = None,
) -> None:
    """Écrit (ou remplace) le template et ses vues. Slugs revalidés avant tout chemin.

    `views=None` : seul le YAML change, le dossier de vues existant est gardé.
    `yaml_name` : fichier YAML à remplacer, s'il ne s'appelle pas `<slug>.yaml`."""
    validate_slug(template_slug, "slug de template")
    for view_slug in views or {}:
        validate_view_slug(view_slug)
    name = yaml_name or f"{template_slug}.yaml"
    if pathlib.PurePath(name).name != name or not name.endswith(".yaml"):
        raise ValueError(f"nom de fichier de template invalide : {name!r}")
    templates_dir.mkdir(parents=True, exist_ok=True)
    staging = pathlib.Path(tempfile.mkdtemp(prefix=f".{template_slug}.staging-", dir=templates_dir))
    try:
        _stage(staging, template_slug, yaml_text, views or {})
        if views is None:
            os.replace(staging / f"{template_slug}.yaml", templates_dir / name)
        else:
            _swap(staging, templates_dir, template_slug, name, bool(views))
    finally:
        shutil.rmtree(staging, ignore_errors=True)


def delete_template_files(yaml_path: pathlib.Path, template_slug: str) -> None:
    """Supprime le YAML d'un template ET son dossier de vues, jamais l'un sans l'autre."""
    validate_slug(template_slug, "slug de template")
    target_views = yaml_path.parent / f"{template_slug}{VIEWS_DIR_SUFFIX}"
    holder = pathlib.Path(
        tempfile.mkdtemp(prefix=f".{template_slug}.deleting-", dir=yaml_path.parent)
    )
    aside = holder / "views"
    try:
        if target_views.exists():
            target_views.rename(aside)
        try:
            yaml_path.unlink()
        except OSError:
            # Le template reste : ses vues reprennent leur place.
            if aside.exists():
                aside.rename(target_views)
            raise
    finally:
        shutil.rmtree(holder, ignore_errors=True)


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
    staging: pathlib.Path,
    templates_dir: pathlib.Path,
    template_slug: str,
    yaml_name: str,
    has_views: bool,
) -> None:
    target_views = templates_dir / f"{template_slug}{VIEWS_DIR_SUFFIX}"
    previous = staging / "previous.views"
    if target_views.exists():
        target_views.rename(previous)
    try:
        if has_views:
            (staging / target_views.name).rename(target_views)
        os.replace(staging / f"{template_slug}.yaml", templates_dir / yaml_name)
    except OSError:
        # Bascule ratée : l'ancienne version des vues reprend sa place.
        if target_views.exists() and previous.exists():
            shutil.rmtree(target_views)
        if previous.exists():
            previous.rename(target_views)
        raise
