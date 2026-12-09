"""Jeu de données des tests de rendu d'une vue de liste (épic Vues de liste, T2).

Un template de test (projet > lot > tâche) importé dans le workspace `test-ws`
(fixture `test_workspace`), un bloc `plan` garni d'un arbre connu, et les gestes :
poser une vue, la rendre, lire le résultat.

Arbre du bloc `plan` (valeurs entre parenthèses) :

    P-Alpha (échéance 2026-03-01, priorité 2)
      L-A1  (en cours, échéance 2026-02-01)
        T-a1-x (fait, estimation 3)
        T-a1-y (à faire, estimation 8)
      L-A2  (aucune valeur, aucune tâche)
    P-Beta  (priorité 1)
      L-B1  (à faire, échéance 2026-01-15)
        T-b1-z (estimation 12)

Les estimations (3, 8, 12) se trient différemment en nombres et en texte : un tri
textuel rendrait 12 avant 3.
"""

from __future__ import annotations

import uuid
from typing import Any

import asyncpg

from docflow.documents import service as doc_svc
from docflow.list_views import render
from docflow.list_views import service as lv_svc
from docflow.list_views.render_schemas import ListViewItem, ListViewRows, SortDir
from docflow.schemas.document import DocumentCreate
from docflow.templates.importer import run_import
from docflow.templates.models import Template

WS = "test-ws"
BLOCK = "plan"

_STATUT = {
    "slug": "statut",
    "label": "Statut",
    "type": "restricted_list",
    "allowed_values": [
        {"slug": "a_faire", "label": "À faire", "position": 0},
        {"slug": "en_cours", "label": "En cours", "position": 1},
        {"slug": "fait", "label": "Fait", "position": 2},
    ],
}

TEMPLATE: dict[str, Any] = {
    "version": 1,
    "template": "rendu-vues",
    "label": "Rendu des vues (tests)",
    "functional_types": [
        {
            "slug": "projet",
            "label": "Projet",
            "parent": None,
            "properties": [
                {"slug": "echeance", "label": "Échéance", "type": "date"},
                {"slug": "priorite", "label": "Priorité", "type": "int"},
            ],
        },
        {
            "slug": "lot",
            "label": "Lot",
            "parent": "projet",
            "properties": [
                _STATUT,
                # Même slug que chez `projet`, autre libellé : une seule colonne.
                {"slug": "echeance", "label": "Date limite", "type": "date"},
            ],
        },
        {
            "slug": "tache",
            "label": "Tâche",
            "parent": "lot",
            "properties": [
                # Même slug que chez `lot`, autres valeurs : un filtre montre
                # celles de SON type.
                {
                    **_STATUT,
                    "allowed_values": [
                        {"slug": "a_faire", "label": "À faire", "position": 0},
                        {"slug": "fait", "label": "Fait", "position": 1},
                        {"slug": "bloque", "label": "Bloqué", "position": 2},
                    ],
                },
                {"slug": "estimation", "label": "Estimation", "type": "int"},
            ],
        },
    ],
}

#: (titre, type, titre du parent, valeurs initiales)
TREE: list[tuple[str, str, str | None, dict[str, str]]] = [
    ("P-Alpha", "projet", None, {"echeance": "2026-03-01", "priorite": "2"}),
    ("L-A1", "lot", "P-Alpha", {"statut": "en_cours", "echeance": "2026-02-01"}),
    ("T-a1-x", "tache", "L-A1", {"statut": "fait", "estimation": "3"}),
    ("T-a1-y", "tache", "L-A1", {"statut": "a_faire", "estimation": "8"}),
    ("L-A2", "lot", "P-Alpha", {}),
    ("P-Beta", "projet", None, {"priorite": "1"}),
    ("L-B1", "lot", "P-Beta", {"statut": "a_faire", "echeance": "2026-01-15"}),
    ("T-b1-z", "tache", "L-B1", {"estimation": "12"}),
]


async def add_block(pool: asyncpg.Pool, slug: str) -> uuid.UUID:
    """Bloc de type `projet` (la racine du template), posé en SQL."""
    bid: uuid.UUID = await pool.fetchval(
        "INSERT INTO data_block (slug, label, functional_type_ref, workspace_technical_key)"
        " SELECT $1, $1, ft.id, w.workspace_technical_key"
        " FROM workspace w JOIN functional_type ft"
        "   ON ft.workspace_technical_key = w.workspace_technical_key AND ft.slug = 'projet'"
        " WHERE w.slug = $2 RETURNING id",
        slug,
        WS,
    )
    return bid


async def seed_plan(pool: asyncpg.Pool) -> dict[str, uuid.UUID]:
    """Importe le template, pose le bloc `plan` et son arbre ; {titre: id}."""
    await run_import(pool, WS, Template.model_validate(TEMPLATE))
    block_id = await add_block(pool, BLOCK)
    ids: dict[str, uuid.UUID] = {}
    for title, type_slug, parent, values in TREE:
        doc = await doc_svc.create_document(
            pool,
            WS,
            DocumentCreate(
                title=title,
                block_id=block_id,
                parent_id=ids[parent] if parent else None,
                functional_type_slug=type_slug,
                properties=values or None,
            ),
        )
        ids[title] = doc.doc_technical_key
    return ids


async def add_view(pool: asyncpg.Pool, content: str, *, block: str = BLOCK) -> uuid.UUID:
    out = await lv_svc.create_block_view(
        pool, WS, block, lv_svc.ListViewCreate(title="Vue", content=content), None
    )
    return out.id


async def rows(
    pool: asyncpg.Pool,
    view_id: uuid.UUID,
    *,
    block: str = BLOCK,
    page: int = 1,
    page_size: int = 50,
    sort: str = "title",
    direction: SortDir = "asc",
    filters: list[str] | None = None,
) -> ListViewRows:
    return await render.render_view(
        pool,
        WS,
        block,
        view_id,
        page=page,
        page_size=page_size,
        sort=sort,
        direction=direction,
        active_filters=filters,
    )


def titles(items: list[ListViewItem]) -> list[str]:
    return [i.title for i in items]


def shape(items: list[ListViewItem]) -> list[Any]:
    """Arbre des titres : un titre seul pour une feuille, (titre, enfants) sinon."""
    return [(i.title, shape(i.children)) if i.children else i.title for i in items]


def cell(item: ListViewItem, slug: str) -> str | None:
    """Ce qu'affiche la cellule `slug` : le slug de la valeur autorisée, ou la valeur."""
    for prop in item.properties:
        if prop.prop_slug == slug:
            return prop.allowed_value_slug or prop.value
    return None
