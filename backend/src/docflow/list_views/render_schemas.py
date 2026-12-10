"""Forme de réponse du rendu d'une vue de liste (épic Vues de liste, T2 et T3)."""

from __future__ import annotations

import datetime
import uuid
from typing import Literal

from pydantic import BaseModel, Field

from docflow.schemas.introspection import PropertyValueBrief

SortDir = Literal["asc", "desc"]

#: Clé de tri toujours disponible, en plus des colonnes de la vue.
TITLE_SORT = "title"


class ListViewColumn(BaseModel):
    """Une colonne de la grille : une propriété, fusionnée par slug entre types.

    `type` (type de la propriété : `restricted_list`, `date`…) laisse l'interface
    placer et dessiner la colonne sans connaître aucun slug."""

    slug: str
    label: str
    type: str


class ListViewFilterValue(BaseModel):
    """Un tag d'un filtre : une valeur autorisée de la propriété, pour le type visé."""

    slug: str
    label: str
    color: str | None = None


class ListViewFilter(BaseModel):
    """Un filtre déclaré par la vue, avec ses tags et ceux qui sont actifs (T3).

    Il n'agit que sur les objets de `type_slug`. Ses tags sont relus à chaque
    rendu : une valeur ajoutée à la propriété depuis l'écriture de la vue y
    apparaît sans retoucher la vue."""

    #: Rang du filtre dans la vue : c'est par lui que la requête désigne ses tags actifs.
    index: int
    type_slug: str
    type_label: str
    property: str
    label: str
    values: list[ListViewFilterValue]
    active: list[str] = Field(default_factory=list)


class ListViewItem(BaseModel):
    """Un objet affiché par la vue, avec les objets du niveau suivant qui en dépendent."""

    id: uuid.UUID
    title: str
    functional_type_slug: str | None
    #: Type de CONTENU du document (`md`, `table-schema`…).
    type: str
    updated_at: datetime.datetime | None = None
    updated_by: str | None = None
    #: Valeurs des seules propriétés en colonne.
    properties: list[PropertyValueBrief] = Field(default_factory=list)
    children: list[ListViewItem] = Field(default_factory=list)


class ListViewRows(BaseModel):
    """Une page de la vue : la pagination porte sur le niveau 1, chaque objet du
    niveau 1 arrive avec ses niveaux suivants complets."""

    view_id: uuid.UUID
    name: str
    columns: list[ListViewColumn]
    sort: str
    dir: SortDir
    page: int
    page_size: int
    #: Nombre d'objets du NIVEAU 1 (ce qui se pagine).
    total: int
    has_next: bool
    items: list[ListViewItem]
    #: Filtres de la vue, dans l'ordre où elle les déclare ; vide si elle n'en a pas.
    filters: list[ListViewFilter] = Field(default_factory=list)
