"""Filtres en tête d'une vue de liste : tags par type d'objet (épic Vues de liste, T3).

Le jeu de données (arbre du bloc `plan`) est décrit dans `list_view_render_helpers`.
Rappel des statuts : L-A1 en_cours, L-A2 —, L-B1 a_faire ; T-a1-x fait,
T-a1-y a_faire, T-b1-z —.
"""

from __future__ import annotations

import asyncpg
import pytest
from fastapi import HTTPException

from tests.list_view_render_helpers import add_view, rows, seed_plan, shape, titles

pytestmark = pytest.mark.usefixtures("test_workspace")

#: Lots puis tâches ; filtre 0 = statut des lots, filtre 1 = statut des tâches.
_LOTS_TACHES = (
    "name: L\nlevels:\n  - in: [lot]\n  - in: [tache]\n"
    "columns:\n  lot: [statut]\n  tache: [statut]\n"
    "filters:\n"
    "  - {property: statut, type: lot, display: tags}\n"
    "  - {property: statut, type: tache, display: tags}\n"
)


async def test_un_tag_par_valeur_du_type_vise(db_pool: asyncpg.Pool) -> None:
    await seed_plan(db_pool)
    out = await rows(db_pool, await add_view(db_pool, _LOTS_TACHES))
    lots, taches = out.filters
    assert (lots.index, lots.type_slug, lots.type_label, lots.property, lots.label) == (
        0,
        "lot",
        "Lot",
        "statut",
        "Statut",
    )
    assert [v.slug for v in lots.values] == ["a_faire", "en_cours", "fait"]
    # Même propriété, autre type : ses valeurs à lui, pas un mélange.
    assert [v.slug for v in taches.values] == ["a_faire", "fait", "bloque"]
    assert lots.active == [] and taches.active == []  # rien d'actif d'office


async def test_une_vue_sans_filtre_n_a_aucun_tag(db_pool: asyncpg.Pool) -> None:
    await seed_plan(db_pool)
    out = await rows(db_pool, await add_view(db_pool, "name: L\nlevels:\n  - in: [lot]\n"))
    assert out.filters == []


async def test_tag_du_niveau_1_masque_les_objets_et_leurs_enfants(db_pool: asyncpg.Pool) -> None:
    await seed_plan(db_pool)
    out = await rows(db_pool, await add_view(db_pool, _LOTS_TACHES), filters=["0:a_faire"])
    assert shape(out.items) == [("L-B1", ["T-b1-z"])]
    assert out.total == 1
    assert out.filters[0].active == ["a_faire"]


async def test_deux_tags_du_meme_filtre_font_un_ou(db_pool: asyncpg.Pool) -> None:
    await seed_plan(db_pool)
    view = await add_view(db_pool, _LOTS_TACHES)
    out = await rows(db_pool, view, filters=["0:a_faire,en_cours"])
    assert titles(out.items) == ["L-A1", "L-B1"]
    # Sans tag actif : tout revient.
    assert titles((await rows(db_pool, view)).items) == ["L-A1", "L-A2", "L-B1"]


async def test_filtre_du_niveau_2_garde_tous_les_parents(db_pool: asyncpg.Pool) -> None:
    await seed_plan(db_pool)
    out = await rows(db_pool, await add_view(db_pool, _LOTS_TACHES), filters=["1:fait"])
    # L-B1 n'a plus de tâche affichée (T-b1-z n'a pas de statut) : il reste, vide.
    assert shape(out.items) == [("L-A1", ["T-a1-x"]), "L-A2", "L-B1"]


async def test_un_filtre_ne_masque_pas_un_autre_type_du_meme_niveau(
    db_pool: asyncpg.Pool,
) -> None:
    await seed_plan(db_pool)
    view = await add_view(
        db_pool,
        "name: M\nlevels:\n  - in: [lot, tache]\n"
        "filters:\n  - {property: statut, type: tache, display: tags}\n",
    )
    out = await rows(db_pool, view, filters=["0:fait"])
    assert titles(out.items) == ["L-A1", "L-A2", "L-B1", "T-a1-x"]


async def test_deux_filtres_sur_deux_types_agissent_chacun_sur_le_sien(
    db_pool: asyncpg.Pool,
) -> None:
    await seed_plan(db_pool)
    view = await add_view(db_pool, _LOTS_TACHES)
    out = await rows(db_pool, view, filters=["0:en_cours", "1:a_faire"])
    assert shape(out.items) == [("L-A1", ["T-a1-y"])]


async def test_filtre_correct_au_dela_d_une_page(db_pool: asyncpg.Pool) -> None:
    await seed_plan(db_pool)
    view = await add_view(
        db_pool,
        "name: T\nlevels:\n  - in: [tache]\n"
        "filters:\n  - {property: statut, type: tache, display: tags}\n",
    )
    first = await rows(db_pool, view, filters=["0:a_faire,fait"], page_size=1)
    assert (titles(first.items), first.total, first.has_next) == (["T-a1-x"], 2, True)
    second = await rows(db_pool, view, filters=["0:a_faire,fait"], page=2, page_size=1)
    assert (titles(second.items), second.has_next) == (["T-a1-y"], False)


async def test_le_tri_reste_applique_avec_un_filtre(db_pool: asyncpg.Pool) -> None:
    await seed_plan(db_pool)
    view = await add_view(db_pool, _LOTS_TACHES)
    out = await rows(db_pool, view, sort="statut", direction="desc", filters=["0:a_faire,en_cours"])
    assert titles(out.items) == ["L-A1", "L-B1"]


async def test_une_valeur_ajoutee_apres_coup_devient_un_tag(db_pool: asyncpg.Pool) -> None:
    await seed_plan(db_pool)
    view = await add_view(db_pool, _LOTS_TACHES)
    await db_pool.execute(
        "INSERT INTO properties_allowed_values (property_def_ref, slug, label, position)"
        " SELECT pd.id, 'annule', 'Annulé', 9 FROM properties_defs pd"
        " JOIN functional_type ft ON ft.id = pd.functional_type_ref"
        " WHERE ft.slug = 'lot' AND pd.slug = 'statut'"
    )
    out = await rows(db_pool, view)
    assert [v.slug for v in out.filters[0].values][-1] == "annule"


@pytest.mark.parametrize(
    ("raw", "needle"),
    [
        (["5:fait"], "rang 5"),
        (["0:bloque"], "bloque"),  # valeur des tâches, pas des lots
        (["x:fait"], "illisible"),
        (["0-fait"], "illisible"),
        (["0:Fait!"], "illisible"),
    ],
)
async def test_tag_ou_rang_inconnu_422(db_pool: asyncpg.Pool, raw: list[str], needle: str) -> None:
    await seed_plan(db_pool)
    view = await add_view(db_pool, _LOTS_TACHES)
    with pytest.raises(HTTPException) as exc:
        await rows(db_pool, view, filters=raw)
    assert exc.value.status_code == 422
    assert needle in str(exc.value.detail)
