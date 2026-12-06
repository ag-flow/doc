"""Vocabulaire de la grammaire d'une vue de liste (épic « Vues de liste », T1).

Une vue est un document à grammaire contrôlée, dans la lignée de `table-schema`.
Ce module ne porte QUE la forme fixe de la grammaire (noms de champs, regex de
slug, valeurs d'affichage admises) — jamais un slug de type, de propriété ou de
valeur du workspace : la neutralité de docflow l'interdit (épic D1).
"""

from __future__ import annotations

import re

#: Seul type d'affichage de filtre admis pour l'instant (épic D6).
DISPLAY_TAGS = "tags"
FILTER_DISPLAYS: tuple[str, ...] = (DISPLAY_TAGS,)

#: Slug d'un type ou d'une propriété du workspace, tel qu'il est cité dans la vue.
SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9_-]*$")

#: Article de grammaire cité dans les erreurs — « 5.10 Grammaire d'une vue de
#: liste (pour agents) », bloc Documentation du workspace docflow.
GRAMMAR_DOC: str | None = "docflow://doc/ae494cf2-3119-4d75-b5e4-08ee82de3b1d"
