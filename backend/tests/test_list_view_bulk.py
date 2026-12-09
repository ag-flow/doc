"""Action en masse dans une vue de liste (épic Vues de liste, T4).

Le jeu de données (arbre du bloc `plan`) est décrit dans `list_view_render_helpers`.
Rappel des statuts : L-A1 en_cours, L-A2 —, L-B1 a_faire ; T-a1-x fait,
T-a1-y a_faire, T-b1-z —.
"""

from __future__ import annotations

import uuid
from typing import Any

import asyncpg
import pytest
from fastapi import HTTPException

from docflow.list_views import bulk
from docflow.list_views.bulk import BulkSetIn, BulkSetOut
from tests.list_view_render_helpers import BLOCK, WS, add_view, seed_plan

pytestmark = pytest.mark.usefixtures("test_workspace")

#: Lots puis tâches ; filtre 0 = statut des lots, filtre 1 = statut des tâches.
_LOTS_TACHES = (
    "name: L\nlevels:\n  - in: [lot]\n  - in: [tache]\n"
    "columns:\n  lot: [statut]\n  tache: [statut]\n"
    "filters:\n"
    "  - {property: statut, type: lot, display: tags}\n"
    "  - {property: statut, type: tache, display: tags}\n"
)

_EVENT = "docflow.document.propertyChanged.v1"


async def _apply(
    pool: asyncpg.Pool,
    view_id: uuid.UUID,
    ids: list[uuid.UUID],
    filter_index: int,
    value: str,
    filters: list[str] | None = None,
) -> BulkSetOut:
    body = BulkSetIn(
        filter_index=filter_index, value=value, document_ids=ids, filters=filters or []
    )
    return await bulk.bulk_set(pool, WS, BLOCK, view_id, body)


async def _statut(pool: asyncpg.Pool, doc_id: uuid.UUID) -> str | None:
    slug: str | None = await pool.fetchval(
        "SELECT pav.slug FROM properties_values pv"
        " JOIN properties_defs pd ON pd.id = pv.property_def_ref"
        " JOIN properties_value_version pvv"
        "   ON pvv.property_value_ref = pv.id AND pvv.version_number = pv.version"
        " JOIN properties_allowed_values pav ON pav.id = pvv.allowed_value_ref"
        " WHERE pv.document_ref = $1 AND pd.slug = 'statut'",
        doc_id,
    )
    return slug


async def _events(pool: asyncpg.Pool, doc_id: uuid.UUID) -> int:
    count: int = await pool.fetchval(
        "SELECT count(*) FROM document_event WHERE document_ref = $1 AND event_code = $2",
        doc_id,
        _EVENT,
    )
    return count


def _counts(out: BulkSetOut) -> tuple[int, int, int, int]:
    return out.changed, out.unchanged, out.skipped, out.hidden


async def test_seuls_les_objets_coches_du_type_vise_changent(db_pool: asyncpg.Pool) -> None:
    ids = await seed_plan(db_pool)
    view = await add_view(db_pool, _LOTS_TACHES)
    picked = [ids[t] for t in ("L-A1", "L-B1", "T-a1-y", "T-b1-z")]
    out = await _apply(db_pool, view, picked, 1, "fait")
    assert _counts(out) == (2, 0, 2, 0)
    assert await _statut(db_pool, ids["T-a1-y"]) == "fait"
    assert await _statut(db_pool, ids["T-b1-z"]) == "fait"  # aucune valeur avant
    # Lots cochés, mais le tag est celui des tâches : ils gardent leur valeur.
    assert await _statut(db_pool, ids["L-A1"]) == "en_cours"
    assert await _statut(db_pool, ids["L-B1"]) == "a_faire"
    # Un objet non coché n'est jamais touché.
    assert await _statut(db_pool, ids["T-a1-x"]) == "fait"


async def test_un_objet_masque_par_un_filtre_n_est_pas_modifie(db_pool: asyncpg.Pool) -> None:
    ids = await seed_plan(db_pool)
    view = await add_view(db_pool, _LOTS_TACHES)
    picked = [ids[t] for t in ("T-a1-x", "T-a1-y", "T-b1-z")]
    # Tâches « à faire » seules affichées : T-a1-x (fait) et T-b1-z (—) sont masquées.
    out = await _apply(db_pool, view, picked, 1, "bloque", filters=["1:a_faire"])
    assert _counts(out) == (1, 0, 0, 2)
    assert await _statut(db_pool, ids["T-a1-y"]) == "bloque"
    assert await _statut(db_pool, ids["T-a1-x"]) == "fait"
    assert await _statut(db_pool, ids["T-b1-z"]) is None


async def test_un_objet_sous_un_parent_masque_n_est_pas_modifie(db_pool: asyncpg.Pool) -> None:
    ids = await seed_plan(db_pool)
    view = await add_view(db_pool, _LOTS_TACHES)
    # Lots « à faire » seuls : L-A1 masqué, et ses tâches avec lui.
    out = await _apply(
        db_pool, view, [ids["T-a1-y"], ids["T-b1-z"]], 1, "fait", filters=["0:a_faire"]
    )
    assert _counts(out) == (1, 0, 0, 1)
    assert await _statut(db_pool, ids["T-a1-y"]) == "a_faire"
    assert await _statut(db_pool, ids["T-b1-z"]) == "fait"


async def test_un_objet_hors_des_niveaux_de_la_vue_n_est_pas_modifie(
    db_pool: asyncpg.Pool,
) -> None:
    ids = await seed_plan(db_pool)
    # La vue ne montre que les tâches : un lot n'y est pas affiché.
    view = await add_view(
        db_pool,
        "name: T\nlevels:\n  - in: [tache]\n"
        "filters:\n  - {property: statut, type: lot, display: tags}\n",
    )
    out = await _apply(db_pool, view, [ids["L-B1"]], 0, "fait")
    assert _counts(out) == (0, 0, 0, 1)
    assert await _statut(db_pool, ids["L-B1"]) == "a_faire"


async def test_un_objet_deja_a_la_valeur_est_compte_inchange(db_pool: asyncpg.Pool) -> None:
    ids = await seed_plan(db_pool)
    view = await add_view(db_pool, _LOTS_TACHES)
    out = await _apply(db_pool, view, [ids["T-a1-x"], ids["T-a1-y"]], 1, "fait")
    assert _counts(out) == (1, 1, 0, 0)
    assert await _events(db_pool, ids["T-a1-x"]) == 0  # rien écrit, rien émis


async def test_rejouer_ne_produit_ni_erreur_ni_doublon(db_pool: asyncpg.Pool) -> None:
    ids = await seed_plan(db_pool)
    view = await add_view(db_pool, _LOTS_TACHES)
    picked = [ids["T-a1-y"], ids["T-b1-z"]]
    first = await _apply(db_pool, view, picked, 1, "bloque")
    again = await _apply(db_pool, view, picked, 1, "bloque")
    assert _counts(first) == (2, 0, 0, 0)
    assert _counts(again) == (0, 2, 0, 0)
    assert [await _events(db_pool, i) for i in picked] == [1, 1]


async def test_chaque_objet_modifie_produit_l_event_d_une_ecriture_unitaire(
    db_pool: asyncpg.Pool,
) -> None:
    ids = await seed_plan(db_pool)
    view = await add_view(db_pool, _LOTS_TACHES)
    await _apply(db_pool, view, [ids["L-A1"], ids["L-A2"]], 0, "fait")
    for title in ("L-A1", "L-A2"):
        business: Any = await db_pool.fetchval(
            "SELECT business FROM document_event WHERE document_ref = $1 AND event_code = $2",
            ids[title],
            _EVENT,
        )
        assert business is not None, title
        assert '"propSlug": "statut"' in business and '"allowedValueSlug": "fait"' in business
        journal = await db_pool.fetchval(
            "SELECT count(*) FROM document_change_log WHERE document_ref = $1 AND nature = 'P'",
            ids[title],
        )
        assert journal >= 1, title


async def test_une_selection_vide_ne_modifie_rien(db_pool: asyncpg.Pool) -> None:
    await seed_plan(db_pool)
    view = await add_view(db_pool, _LOTS_TACHES)
    assert _counts(await _apply(db_pool, view, [], 1, "fait")) == (0, 0, 0, 0)


async def test_aucun_coche_du_type_vise_ne_modifie_rien(db_pool: asyncpg.Pool) -> None:
    ids = await seed_plan(db_pool)
    view = await add_view(db_pool, _LOTS_TACHES)
    out = await _apply(db_pool, view, [ids["L-A1"], ids["L-B1"]], 1, "fait")
    assert _counts(out) == (0, 0, 2, 0)


async def test_un_echec_n_en_modifie_aucun(
    db_pool: asyncpg.Pool, monkeypatch: pytest.MonkeyPatch
) -> None:
    ids = await seed_plan(db_pool)
    view = await add_view(db_pool, _LOTS_TACHES)
    real = bulk.write_property_value
    calls: list[uuid.UUID] = []

    async def _second_fails(conn: asyncpg.Connection, *args: Any, **kwargs: Any) -> Any:
        calls.append(args[1])
        if len(calls) == 2:
            raise HTTPException(status_code=422, detail="valeur refusée par une contrainte")
        return await real(conn, *args, **kwargs)

    monkeypatch.setattr(bulk, "write_property_value", _second_fails)
    picked = [ids["T-a1-y"], ids["T-b1-z"]]
    with pytest.raises(HTTPException) as exc:
        await _apply(db_pool, view, picked, 1, "bloque")
    assert exc.value.status_code == 422
    failed = {ids["T-a1-y"]: "T-a1-y", ids["T-b1-z"]: "T-b1-z"}[calls[1]]
    assert failed in str(exc.value.detail) and "contrainte" in str(exc.value.detail)
    # Le premier objet écrit est annulé avec le reste : tout ou rien.
    assert await _statut(db_pool, ids["T-a1-y"]) == "a_faire"
    assert await _statut(db_pool, ids["T-b1-z"]) is None
    assert [await _events(db_pool, i) for i in picked] == [0, 0]


async def test_un_objet_d_un_autre_bloc_refuse_toute_l_operation(db_pool: asyncpg.Pool) -> None:
    ids = await seed_plan(db_pool)
    view = await add_view(db_pool, _LOTS_TACHES)
    stranger = uuid.uuid4()
    with pytest.raises(HTTPException) as exc:
        await _apply(db_pool, view, [ids["T-a1-y"], stranger], 1, "fait")
    assert exc.value.status_code == 422
    assert str(stranger) in str(exc.value.detail)
    assert await _statut(db_pool, ids["T-a1-y"]) == "a_faire"


@pytest.mark.parametrize(
    ("filter_index", "value", "filters", "needle"),
    [
        (2, "fait", [], "filtre inconnu"),
        (1, "en_cours", [], "tag inconnu"),  # valeur des lots, pas des tâches
        (1, "fait", ["x"], "filtre illisible"),
        (1, "fait", ["1:nope"], "tag inconnu"),
    ],
)
async def test_une_demande_incoherente_est_refusee(
    db_pool: asyncpg.Pool, filter_index: int, value: str, filters: list[str], needle: str
) -> None:
    ids = await seed_plan(db_pool)
    view = await add_view(db_pool, _LOTS_TACHES)
    with pytest.raises(HTTPException) as exc:
        await _apply(db_pool, view, [ids["T-a1-y"]], filter_index, value, filters)
    assert exc.value.status_code == 422
    assert needle in str(exc.value.detail)
    assert await _statut(db_pool, ids["T-a1-y"]) == "a_faire"


async def test_une_vue_d_un_autre_bloc_est_introuvable(db_pool: asyncpg.Pool) -> None:
    ids = await seed_plan(db_pool)
    with pytest.raises(HTTPException) as exc:
        await _apply(db_pool, uuid.uuid4(), [ids["T-a1-y"]], 1, "fait")
    assert exc.value.status_code == 404


async def test_deux_cents_objets_en_une_operation(db_pool: asyncpg.Pool) -> None:
    from docflow.documents import service as doc_svc
    from docflow.schemas.document import DocumentCreate

    ids = await seed_plan(db_pool)
    block_id = await db_pool.fetchval("SELECT id FROM data_block WHERE slug = $1", BLOCK)
    created = []
    for n in range(200):
        doc = await doc_svc.create_document(
            db_pool,
            WS,
            DocumentCreate(
                title=f"T-{n:03d}",
                block_id=block_id,
                parent_id=ids["L-B1"],
                functional_type_slug="tache",
            ),
        )
        created.append(doc.doc_technical_key)
    view = await add_view(db_pool, _LOTS_TACHES)
    out = await _apply(db_pool, view, created, 1, "fait")
    assert _counts(out) == (200, 0, 0, 0)
    done = await db_pool.fetchval(
        "SELECT count(*) FROM document_event WHERE document_ref = ANY($1::uuid[])"
        " AND event_code = $2",
        created,
        _EVENT,
    )
    assert done == 200
