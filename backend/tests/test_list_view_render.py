"""Rendu d'une vue de liste : niveaux, colonnes, tri serveur, erreurs (épic Vues de liste, T2).

Le jeu de données (arbre du bloc `plan`) est décrit dans `list_view_render_helpers`.
"""

from __future__ import annotations

import uuid

import asyncpg
import pytest
from fastapi import HTTPException

from tests.list_view_render_helpers import add_block, add_view, cell, rows, seed_plan, shape, titles

pytestmark = pytest.mark.usefixtures("test_workspace")


# ── Niveaux ──────────────────────────────────────────────────────────────────


async def test_niveau_1_d_un_type_jamais_racine_est_a_plat(db_pool: asyncpg.Pool) -> None:
    await seed_plan(db_pool)
    view = await add_view(db_pool, "name: Tâches\nlevels:\n  - in: [tache]\n")
    out = await rows(db_pool, view)
    assert out.total == 3
    assert shape(out.items) == ["T-a1-x", "T-a1-y", "T-b1-z"]


async def test_un_seul_niveau_sans_in_montre_tout_le_bloc_a_plat(db_pool: asyncpg.Pool) -> None:
    await seed_plan(db_pool)
    view = await add_view(db_pool, "name: Tout\nlevels:\n  - {}\n")
    out = await rows(db_pool, view)
    assert out.total == 8
    assert all(not i.children for i in out.items)


async def test_plusieurs_niveaux_sans_in_partent_des_racines(db_pool: asyncpg.Pool) -> None:
    await seed_plan(db_pool)
    view = await add_view(db_pool, "name: Arbre\nlevels:\n  - {}\n  - {}\n")
    out = await rows(db_pool, view)
    assert out.total == 2
    # Sans `IN`, le niveau 2 montre les enfants directs : pas les tâches.
    assert shape(out.items) == [("P-Alpha", ["L-A1", "L-A2"]), ("P-Beta", ["L-B1"])]


async def test_un_parent_sans_enfant_reste_affiche(db_pool: asyncpg.Pool) -> None:
    await seed_plan(db_pool)
    view = await add_view(db_pool, "name: Lots\nlevels:\n  - in: [lot]\n  - in: [tache]\n")
    out = await rows(db_pool, view)
    assert shape(out.items) == [
        ("L-A1", ["T-a1-x", "T-a1-y"]),
        "L-A2",
        ("L-B1", ["T-b1-z"]),
    ]


async def test_le_niveau_2_prend_les_descendants_les_plus_proches(db_pool: asyncpg.Pool) -> None:
    await seed_plan(db_pool)
    view = await add_view(db_pool, "name: P\nlevels:\n  - in: [projet]\n  - in: [tache]\n")
    out = await rows(db_pool, view)
    # Les lots intermédiaires sont traversés sans être montrés.
    assert shape(out.items) == [("P-Alpha", ["T-a1-x", "T-a1-y"]), ("P-Beta", ["T-b1-z"])]


async def test_la_descente_s_arrete_au_premier_objet_retenu(db_pool: asyncpg.Pool) -> None:
    await seed_plan(db_pool)
    view = await add_view(db_pool, "name: P\nlevels:\n  - in: [projet]\n  - in: [lot, tache]\n")
    out = await rows(db_pool, view)
    # Les tâches sont sous des lots déjà retenus : elles relèvent du niveau d'après.
    assert shape(out.items) == [("P-Alpha", ["L-A1", "L-A2"]), ("P-Beta", ["L-B1"])]


async def test_trois_niveaux(db_pool: asyncpg.Pool) -> None:
    await seed_plan(db_pool)
    view = await add_view(
        db_pool, "name: P\nlevels:\n  - in: [projet]\n  - in: [lot]\n  - in: [tache]\n"
    )
    out = await rows(db_pool, view)
    assert shape(out.items) == [
        ("P-Alpha", [("L-A1", ["T-a1-x", "T-a1-y"]), "L-A2"]),
        ("P-Beta", [("L-B1", ["T-b1-z"])]),
    ]


async def test_bloc_vide(db_pool: asyncpg.Pool) -> None:
    await seed_plan(db_pool)
    await add_block(db_pool, "vide")
    view = await add_view(db_pool, "name: V\nlevels:\n  - in: [tache]\n", block="vide")
    out = await rows(db_pool, view, block="vide")
    assert (out.total, out.items, out.has_next) == (0, [], False)


# ── Colonnes ─────────────────────────────────────────────────────────────────


async def test_deux_colonnes_de_meme_slug_n_en_font_qu_une(db_pool: asyncpg.Pool) -> None:
    await seed_plan(db_pool)
    view = await add_view(
        db_pool,
        "name: P\nlevels:\n  - in: [projet]\n  - in: [lot]\n"
        "columns:\n  projet: [echeance, priorite]\n  lot: [statut, echeance]\n",
    )
    out = await rows(db_pool, view)
    # Ordre de déclaration ; libellé et type sont ceux du premier type qui la déclare.
    assert [(c.slug, c.label, c.type) for c in out.columns] == [
        ("echeance", "Échéance", "date"),
        ("priorite", "Priorité", "int"),
        ("statut", "Statut", "restricted_list"),
    ]
    alpha = out.items[0]
    assert cell(alpha, "echeance") == "2026-03-01"
    assert cell(alpha.children[0], "echeance") == "2026-02-01"  # L-A1, même colonne
    assert cell(alpha.children[1], "echeance") is None  # L-A2 : cellule vide
    assert cell(alpha, "statut") is None  # un projet n'a pas de statut


async def test_une_vue_sans_colonne_n_a_que_le_titre(db_pool: asyncpg.Pool) -> None:
    await seed_plan(db_pool)
    view = await add_view(db_pool, "name: T\nlevels:\n  - in: [tache]\n")
    out = await rows(db_pool, view)
    assert out.columns == []
    assert all(i.properties == [] for i in out.items)


# ── Tri ──────────────────────────────────────────────────────────────────────


async def test_tri_par_valeur_autorisee_puis_enfants_dans_leur_parent(
    db_pool: asyncpg.Pool,
) -> None:
    await seed_plan(db_pool)
    view = await add_view(
        db_pool,
        "name: L\nlevels:\n  - in: [lot]\n  - in: [tache]\n"
        "columns:\n  lot: [statut]\n  tache: [statut]\n",
    )
    asc = await rows(db_pool, view, sort="statut")
    # Ordre des valeurs autorisées ; sans valeur en dernier ; les tâches restent
    # sous leur lot, triées entre elles.
    assert shape(asc.items) == [
        ("L-B1", ["T-b1-z"]),
        ("L-A1", ["T-a1-y", "T-a1-x"]),
        "L-A2",
    ]
    desc = await rows(db_pool, view, sort="statut", direction="desc")
    assert shape(desc.items) == [
        ("L-A1", ["T-a1-x", "T-a1-y"]),
        ("L-B1", ["T-b1-z"]),
        "L-A2",
    ]


async def test_tri_par_date_sans_valeur_en_dernier(db_pool: asyncpg.Pool) -> None:
    await seed_plan(db_pool)
    view = await add_view(db_pool, "name: L\nlevels:\n  - in: [lot]\ncolumns:\n  lot: [echeance]\n")
    asc = await rows(db_pool, view, sort="echeance")
    assert titles(asc.items) == ["L-B1", "L-A1", "L-A2"]
    desc = await rows(db_pool, view, sort="echeance", direction="desc")
    assert titles(desc.items) == ["L-A1", "L-B1", "L-A2"]


async def test_tri_numerique_et_au_dela_d_une_page(db_pool: asyncpg.Pool) -> None:
    await seed_plan(db_pool)
    view = await add_view(
        db_pool, "name: T\nlevels:\n  - in: [tache]\ncolumns:\n  tache: [estimation]\n"
    )
    first = await rows(db_pool, view, sort="estimation", direction="desc", page_size=2)
    assert titles(first.items) == ["T-b1-z", "T-a1-y"]  # 12 puis 8 : tri numérique
    assert (first.total, first.has_next) == (3, True)
    second = await rows(db_pool, view, sort="estimation", direction="desc", page=2, page_size=2)
    assert titles(second.items) == ["T-a1-x"]
    assert second.has_next is False


async def test_tri_par_titre_descendant(db_pool: asyncpg.Pool) -> None:
    await seed_plan(db_pool)
    view = await add_view(db_pool, "name: P\nlevels:\n  - in: [projet]\n  - in: [lot]\n")
    out = await rows(db_pool, view, direction="desc")
    assert shape(out.items) == [("P-Beta", ["L-B1"]), ("P-Alpha", ["L-A2", "L-A1"])]


async def test_tri_sur_une_colonne_absente_d_un_niveau(db_pool: asyncpg.Pool) -> None:
    await seed_plan(db_pool)
    view = await add_view(
        db_pool,
        "name: P\nlevels:\n  - in: [projet]\n  - in: [lot]\ncolumns:\n  lot: [statut]\n",
    )
    out = await rows(db_pool, view, sort="statut")
    # Aucun projet n'a de statut : ils gardent l'ordre du titre ; les lots sont triés.
    assert shape(out.items) == [("P-Alpha", ["L-A1", "L-A2"]), ("P-Beta", ["L-B1"])]


# ── Erreurs ──────────────────────────────────────────────────────────────────


async def test_tri_inconnu_422(db_pool: asyncpg.Pool) -> None:
    await seed_plan(db_pool)
    view = await add_view(db_pool, "name: T\nlevels:\n  - in: [tache]\n")
    with pytest.raises(HTTPException) as exc:
        await rows(db_pool, view, sort="estimation")  # pas une colonne de la vue
    assert exc.value.status_code == 422
    assert "estimation" in str(exc.value.detail)


async def test_vue_devenue_invalide_422_dit_quoi_corriger(db_pool: asyncpg.Pool) -> None:
    await seed_plan(db_pool)
    view = await add_view(
        db_pool, "name: T\nlevels:\n  - in: [tache]\ncolumns:\n  tache: [estimation]\n"
    )
    await db_pool.execute("DELETE FROM properties_defs WHERE slug = 'estimation'")
    with pytest.raises(HTTPException) as exc:
        await rows(db_pool, view)
    assert exc.value.status_code == 422
    detail = exc.value.detail
    assert isinstance(detail, dict) and detail["code"] == "list_view_invalid"
    assert any("estimation" in str(issue) for issue in detail["issues"])


async def test_vue_d_un_autre_bloc_404(db_pool: asyncpg.Pool) -> None:
    await seed_plan(db_pool)
    await add_block(db_pool, "autre")
    other = await add_view(db_pool, "name: V\nlevels:\n  - in: [tache]\n", block="autre")
    for view_id in (other, uuid.uuid4()):
        with pytest.raises(HTTPException) as exc:
            await rows(db_pool, view_id)
        assert exc.value.status_code == 404


async def test_un_objet_ordinaire_n_est_pas_une_vue_404(db_pool: asyncpg.Pool) -> None:
    ids = await seed_plan(db_pool)
    with pytest.raises(HTTPException) as exc:
        await rows(db_pool, ids["P-Alpha"])
    assert exc.value.status_code == 404
