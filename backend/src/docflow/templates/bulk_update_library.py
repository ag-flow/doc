"""Bibliothèque de templates vue par la mise à jour groupée : lue une fois par
opération, pour que toutes les entrées voient le même état des fichiers.

Les lectures de fichiers passent par `asyncio.to_thread` : jamais d'I/O bloquante
dans la boucle. Une vue manquante ou invalide n'est pas levée : elle devient la
raison des entrées de ce template, les autres continuent.
"""

from __future__ import annotations

import asyncio
import pathlib

from docflow.templates import catalog
from docflow.templates.bundle import TemplateBundle, load_bundle
from docflow.templates.models import Template


class Library:
    """Templates de la bibliothèque, lus une fois par opération (fichiers : hors boucle)."""

    def __init__(self, directory: pathlib.Path) -> None:
        self._directory = directory
        self._templates: dict[str, tuple[pathlib.Path, Template]] = {}
        self._bundles: dict[str, TemplateBundle | Exception] = {}

    async def load(self) -> None:
        entries = await asyncio.to_thread(lambda: list(catalog.iter_templates(self._directory)))
        self._templates = {tpl.template: (path, tpl) for path, tpl in entries}

    def template(self, slug: str) -> Template | None:
        entry = self._templates.get(slug)
        return entry[1] if entry else None

    async def bundle(self, slug: str) -> TemplateBundle | Exception | None:
        """Le template et ses vues ; l'erreur de lecture, rendue et non levée, devient la
        raison de l'entrée. None : plus dans la bibliothèque."""
        if slug not in self._templates:
            return None
        if slug not in self._bundles:
            try:
                self._bundles[slug] = await asyncio.to_thread(load_bundle, self._templates[slug][0])
            except Exception as e:  # vue manquante ou invalide : raison de l'entrée
                self._bundles[slug] = e
        return self._bundles[slug]


async def load_library(directory: pathlib.Path) -> Library:
    library = Library(directory)
    await library.load()
    return library
