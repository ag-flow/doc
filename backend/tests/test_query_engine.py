"""Suite du moteur de requête (QuerySpec) : opérateurs typés, tri, projection,
type_slugs, sécurité (injection), pagination."""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator

import asyncpg
import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from docflow.documents import service as doc_svc
from docflow.documents.block_query import query_documents
from docflow.properties import service as prop_svc
from docflow.schemas.document import DocumentCreate
from docflow.schemas.properties import AllowedValueCreate, PropertiesDefCreate
from docflow.schemas.query import FilterClause, QuerySpec, SortKey
from docflow.schemas.types import FunctionalTypeCreate
from docflow.types import service as type_svc

_WS = "test-ws"


async def _setup(pool: asyncpg.Pool) -> uuid.UUID:
    await type_svc.create_type(pool, _WS, FunctionalTypeCreate(slug="task", label="Task"))
    await type_svc.create_type(
        pool, _WS, FunctionalTypeCreate(slug="subtask", label="Subtask", parent_slug="task")
    )
    wk: uuid.UUID = await pool.fetchval(
        "SELECT workspace_technical_key FROM workspace WHERE slug=$1", _WS
    )
    task_ft: uuid.UUID = await pool.fetchval(
        "SELECT id FROM functional_type WHERE workspace_technical_key=$1 AND slug='task'", wk
    )
    block_id: uuid.UUID = await pool.fetchval(
        "INSERT INTO data_block (slug,label,functional_type_ref,workspace_technical_key) "
        "VALUES ('tasks','Tasks',$1,$2) RETURNING id",
        task_ft,
        wk,
    )
    await prop_svc.create_def(
        pool,
        _WS,
        "task",
        PropertiesDefCreate(slug="statut", label="Statut", type="restricted_list"),
    )
    for slug, label, pos in [("todo", "À faire", 0), ("doing", "En cours", 1), ("done", "Fait", 2)]:
        await prop_svc.create_allowed_value(
            pool, _WS, "task", "statut", AllowedValueCreate(slug=slug, label=label, position=pos)
        )
    await prop_svc.create_def(
        pool, _WS, "task", PropertiesDefCreate(slug="priorite", label="Priorité", type="int")
    )
    await prop_svc.create_def(
        pool, _WS, "task", PropertiesDefCreate(slug="titre_court", label="Titre", type="text")
    )
    await prop_svc.create_def(
        pool, _WS, "task", PropertiesDefCreate(slug="echeance", label="Échéance", type="date")
    )

    rows = [
        ("t1", "T1", "todo", "1", "Alpha review", "2026-01-10"),
        ("t2", "T2", "doing", "5", "Beta report", "2026-03-15"),
        ("t3", "T3", "done", "3", "Gamma alpha", "2026-02-01"),
        ("t4", "T4", "todo", "10", "delta", "2026-05-20"),
    ]
    first_id: uuid.UUID | None = None
    for slug, title, statut, prio, titre, ech in rows:
        doc = await doc_svc.create_document(
            pool,
            _WS,
            DocumentCreate(
                title=title,
                slug=slug,
                block_id=block_id,
                functional_type_slug="task",
                properties={
                    "statut": statut,
                    "priorite": prio,
                    "titre_court": titre,
                    "echeance": ech,
                },
            ),
        )
        first_id = first_id or doc.doc_technical_key
    # Un subtask sous T1 (pour type_slugs).
    assert first_id is not None
    await doc_svc.create_document(
        pool,
        _WS,
        DocumentCreate(
            title="S1",
            slug="s1",
            block_id=block_id,
            functional_type_slug="subtask",
            parent_id=first_id,
        ),
    )
    return block_id


def _spec(**kw: object) -> QuerySpec:
    kw.setdefault("workspace_slug", _WS)
    kw.setdefault("block_slug", "tasks")
    return QuerySpec(**kw)  # type: ignore[arg-type]


async def _titles(pool: asyncpg.Pool, **kw: object) -> list[str]:
    page = await query_documents(pool, _WS, _spec(**kw))
    return [o.title for o in page.objects]


# ── Opérateurs restricted_list ────────────────────────────────────────────────


async def test_eq_and_in(db_pool: asyncpg.Pool, test_workspace: dict) -> None:
    await _setup(db_pool)
    assert set(
        await _titles(db_pool, filters=[FilterClause(prop="statut", op="eq", value="done")])
    ) == {"T3"}
    got = set(
        await _titles(
            db_pool, filters=[FilterClause(prop="statut", op="in", values=["todo", "done"])]
        )
    )
    assert got == {"T1", "T3", "T4"}


# ── Opérateurs text ───────────────────────────────────────────────────────────


async def test_text_contains_starts_with(db_pool: asyncpg.Pool, test_workspace: dict) -> None:
    await _setup(db_pool)
    assert set(
        await _titles(
            db_pool, filters=[FilterClause(prop="titre_court", op="contains", value="alpha")]
        )
    ) == {"T1", "T3"}
    assert set(
        await _titles(
            db_pool, filters=[FilterClause(prop="titre_court", op="starts_with", value="beta")]
        )
    ) == {"T2"}
    assert set(
        await _titles(db_pool, filters=[FilterClause(prop="titre_court", op="eq", value="delta")])
    ) == {"T4"}


# ── Opérateurs int ────────────────────────────────────────────────────────────


async def test_int_operators(db_pool: asyncpg.Pool, test_workspace: dict) -> None:
    await _setup(db_pool)
    assert set(
        await _titles(db_pool, filters=[FilterClause(prop="priorite", op="eq", value="5")])
    ) == {"T2"}
    assert set(
        await _titles(db_pool, filters=[FilterClause(prop="priorite", op="lt", value="5")])
    ) == {"T1", "T3"}
    assert set(
        await _titles(db_pool, filters=[FilterClause(prop="priorite", op="gt", value="5")])
    ) == {"T4"}
    assert set(
        await _titles(
            db_pool, filters=[FilterClause(prop="priorite", op="between", values=["3", "10"])]
        )
    ) == {"T2", "T3", "T4"}


# ── Opérateurs date ───────────────────────────────────────────────────────────


async def test_date_operators(db_pool: asyncpg.Pool, test_workspace: dict) -> None:
    await _setup(db_pool)
    assert set(
        await _titles(
            db_pool, filters=[FilterClause(prop="echeance", op="before", value="2026-02-15")]
        )
    ) == {"T1", "T3"}
    assert set(
        await _titles(
            db_pool, filters=[FilterClause(prop="echeance", op="after", value="2026-02-15")]
        )
    ) == {"T2", "T4"}
    assert set(
        await _titles(
            db_pool,
            filters=[
                FilterClause(prop="echeance", op="between", values=["2026-02-01", "2026-04-01"])
            ],
        )
    ) == {"T2", "T3"}


# ── Indépendance vis-à-vis du plan d'exécution ───────────────────────────────

# Plan « parcours complet + hash join », que Postgres peut choisir seul selon ses
# statistiques : la condition typée y est évaluée sur toutes les valeurs de la
# table, pas seulement sur celles de la propriété filtrée.
_FORCED_SCAN = {"enable_nestloop": "off", "enable_indexscan": "off", "enable_bitmapscan": "off"}


@pytest.fixture()
async def forced_scan_pool(
    test_schema_url: str, apply_migrations: None
) -> AsyncIterator[asyncpg.Pool]:
    pool: asyncpg.Pool = await asyncpg.create_pool(  # type: ignore[assignment]
        dsn=test_schema_url, min_size=1, max_size=1, server_settings=_FORCED_SCAN
    )
    try:
        yield pool
    finally:
        await pool.close()


@pytest.mark.parametrize(
    ("clause", "expected"),
    [
        (FilterClause(prop="priorite", op="lt", value="5"), {"T1", "T3"}),
        (FilterClause(prop="echeance", op="before", value="2026-02-15"), {"T1", "T3"}),
    ],
    ids=["int", "date"],
)
async def test_typed_filter_never_casts_other_values(
    db_pool: asyncpg.Pool,
    forced_scan_pool: asyncpg.Pool,
    test_workspace: dict,
    clause: FilterClause,
    expected: set[str],
) -> None:
    """Un filtre int/date ne caste jamais une valeur qui n'est pas de son type
    (« Alpha review », « 1 »…), quel que soit le plan choisi par Postgres."""
    await _setup(db_pool)
    assert set(await _titles(forced_scan_pool, filters=[clause])) == expected


# ── Tri ───────────────────────────────────────────────────────────────────────


async def test_sort_int_and_title(db_pool: asyncpg.Pool, test_workspace: dict) -> None:
    await _setup(db_pool)
    asc = await _titles(db_pool, type_slugs=["task"], sort=[SortKey(key="priorite", dir="asc")])
    assert asc == ["T1", "T3", "T2", "T4"]  # 1,3,5,10
    desc = await _titles(db_pool, type_slugs=["task"], sort=[SortKey(key="priorite", dir="desc")])
    assert desc == ["T4", "T2", "T3", "T1"]


async def test_sort_by_updated_at(db_pool: asyncpg.Pool, test_workspace: dict) -> None:
    """Le moteur trie par updated_at (clé transverse, comme title/created_at)."""
    await _setup(db_pool)
    for title, ts in {
        "T1": "2026-01-01T00:00:00Z",
        "T2": "2026-04-01T00:00:00Z",
        "T3": "2026-02-01T00:00:00Z",
        "T4": "2026-03-01T00:00:00Z",
    }.items():
        await db_pool.execute(
            "UPDATE document SET updated_at = $1::text::timestamptz WHERE title = $2", ts, title
        )
    desc = await _titles(db_pool, type_slugs=["task"], sort=[SortKey(key="updated_at", dir="desc")])
    assert desc == ["T2", "T4", "T3", "T1"]
    asc = await _titles(db_pool, type_slugs=["task"], sort=[SortKey(key="updated_at", dir="asc")])
    assert asc == ["T1", "T3", "T4", "T2"]


async def test_sort_restricted_list_by_pipeline(
    db_pool: asyncpg.Pool, test_workspace: dict
) -> None:
    """Une restricted_list se trie par ordre de pipeline (position), pas alphabétique."""
    await _setup(db_pool)
    page = await query_documents(
        db_pool, _WS, _spec(type_slugs=["task"], sort=[SortKey(key="statut", dir="asc")])
    )
    positions = []
    for o in page.objects:
        st = next((p.allowed_value_slug for p in o.properties if p.prop_slug == "statut"), None)
        positions.append({"todo": 0, "doing": 1, "done": 2}[st])
    assert positions == sorted(positions)  # non-décroissant : todo < doing < done


# ── include_ancestors : l'arbre élagué ────────────────────────────────────────


async def test_sans_le_drapeau_la_reponse_est_inchangee(
    db_pool: asyncpg.Pool, test_workspace: dict
) -> None:
    """Contrat MCP : enrichir en silence fausserait la logique d'un appelant."""
    await _setup(db_pool)
    page = await query_documents(
        db_pool, _WS, _spec(filters=[FilterClause(prop="statut", op="eq", value="todo")])
    )
    assert {o.title for o in page.objects} == {"T1", "T4"}
    assert all(o.matched for o in page.objects)


async def test_ancetres_remontes_et_marques_comme_contexte(
    db_pool: asyncpg.Pool, test_workspace: dict
) -> None:
    # S1 est un subtask sous T1. Filtrer sur le type `subtask` ne rend que S1 —
    # sans son parent, l'arbre affiché n'aurait aucun sens.
    await _setup(db_pool)
    page = await query_documents(
        db_pool, _WS, _spec(type_slugs=["subtask"], include_ancestors=True)
    )

    par_titre = {o.title: o for o in page.objects}
    assert par_titre["S1"].matched is True
    assert par_titre["T1"].matched is False, "l'ancêtre est du CONTEXTE, pas un résultat"
    assert par_titre["S1"].parent_id == par_titre["T1"].id


async def test_total_ne_compte_QUE_les_resultats(
    db_pool: asyncpg.Pool, test_workspace: dict
) -> None:
    """« 12 documents » doit vouloir dire douze résultats — pas douze résultats
    plus le chemin qui y mène."""
    await _setup(db_pool)
    page = await query_documents(
        db_pool, _WS, _spec(type_slugs=["subtask"], include_ancestors=True)
    )

    assert page.total == 1
    assert len(page.objects) == 2  # S1 + son ancêtre T1


async def test_un_resultat_a_la_racine_n_ajoute_aucun_ancetre(
    db_pool: asyncpg.Pool, test_workspace: dict
) -> None:
    await _setup(db_pool)
    page = await query_documents(
        db_pool, _WS, _spec(type_slugs=["task"], include_ancestors=True)
    )

    assert all(o.matched for o in page.objects)
    assert all(o.parent_id is None for o in page.objects)


async def test_un_ancetre_commun_n_est_remonte_qu_une_fois(
    db_pool: asyncpg.Pool, test_workspace: dict
) -> None:
    # Deux subtasks sous le MÊME parent : le dédoublonnage est fait par le
    # `UNION` du CTE, pas par l'appelant.
    block_id = await _setup(db_pool)
    t1_id: uuid.UUID = await db_pool.fetchval(
        "SELECT doc_technical_key FROM document WHERE title='T1'"
    )
    await doc_svc.create_document(
        db_pool,
        _WS,
        DocumentCreate(
            title="S2", slug="s2", block_id=block_id,
            functional_type_slug="subtask", parent_id=t1_id,
        ),
    )

    page = await query_documents(
        db_pool, _WS, _spec(type_slugs=["subtask"], include_ancestors=True)
    )

    assert page.total == 2
    assert [o.title for o in page.objects].count("T1") == 1


async def test_parent_id_est_toujours_remonte(
    db_pool: asyncpg.Pool, test_workspace: dict
) -> None:
    """Sans lui, le front ne peut pas reconstruire l'arbre."""
    await _setup(db_pool)
    page = await query_documents(db_pool, _WS, _spec(type_slugs=["subtask"]))
    assert page.objects[0].parent_id is not None


# ── content_types : l'autre axe ───────────────────────────────────────────────


async def _seed_content_types(pool: asyncpg.Pool, block_id: uuid.UUID) -> None:
    """Deux documents de GRAMMAIRE différente, même type fonctionnel.

    C'est le cas qui distingue les deux axes : si `content_types` retombait sur le
    type fonctionnel, ces deux-là seraient indiscernables."""
    # Contenus VALIDES : les codecs refusent un corps vide (F9), et c'est voulu —
    # on ne contourne pas la validation pour les besoins d'un test.
    bodies = {
        "model-layout": "schemaVersion: 1\nentities: []\n",
        "table-schema": "name: entite\nfields:\n  - name: id\n    type: uuid\n",
    }
    for slug, title, ct in [("m1", "Modele", "model-layout"), ("e1", "Entite", "table-schema")]:
        await doc_svc.create_document(
            pool,
            _WS,
            DocumentCreate(
                title=title,
                slug=slug,
                block_id=block_id,
                functional_type_slug="task",
                content_type=ct,
                content=bodies[ct],
            ),
        )


async def test_content_types_filtre_sur_la_grammaire(
    db_pool: asyncpg.Pool, test_workspace: dict
) -> None:
    block_id = await _setup(db_pool)
    await _seed_content_types(db_pool, block_id)

    assert set(await _titles(db_pool, content_types=["model-layout"])) == {"Modele"}
    assert set(await _titles(db_pool, content_types=["table-schema"])) == {"Entite"}
    # Les documents markdown de la fixture : tout le reste.
    md = set(await _titles(db_pool, content_types=["md"]))
    assert {"T1", "T2", "T3", "T4", "S1"} <= md
    assert "Modele" not in md and "Entite" not in md


async def test_content_types_plusieurs_valeurs(
    db_pool: asyncpg.Pool, test_workspace: dict
) -> None:
    block_id = await _setup(db_pool)
    await _seed_content_types(db_pool, block_id)

    assert set(await _titles(db_pool, content_types=["model-layout", "table-schema"])) == {
        "Modele",
        "Entite",
    }


async def test_content_types_et_type_slugs_se_combinent(
    db_pool: asyncpg.Pool, test_workspace: dict
) -> None:
    """Les deux axes sont indépendants : les croiser restreint, ne remplace pas."""
    block_id = await _setup(db_pool)
    await _seed_content_types(db_pool, block_id)

    # `Modele` est un `task` en `model-layout` : les deux clauses passent.
    assert set(
        await _titles(db_pool, type_slugs=["task"], content_types=["model-layout"])
    ) == {"Modele"}
    # `S1` est un `subtask` en `md` : la grammaire passe, le type fonctionnel non.
    assert await _titles(db_pool, type_slugs=["subtask"], content_types=["model-layout"]) == []


async def test_content_types_vide_ou_absent_ne_filtre_rien(
    db_pool: asyncpg.Pool, test_workspace: dict
) -> None:
    """Une liste vide ≡ aucune restriction — sinon on masquerait tout le bloc."""
    block_id = await _setup(db_pool)
    await _seed_content_types(db_pool, block_id)

    sans = set(await _titles(db_pool))
    assert set(await _titles(db_pool, content_types=[])) == sans
    assert set(await _titles(db_pool, content_types=None)) == sans


async def test_content_types_inconnu_ne_rend_rien_sans_lever(
    db_pool: asyncpg.Pool, test_workspace: dict
) -> None:
    """Un type absent du bloc est une réponse vide, pas une erreur : le filtre est
    une question, pas une assertion sur le contenu du bloc."""
    await _setup(db_pool)
    assert await _titles(db_pool, content_types=["type-qui-nexiste-pas"]) == []


async def test_content_types_ne_sinjecte_pas(
    db_pool: asyncpg.Pool, test_workspace: dict
) -> None:
    """La valeur passe en paramètre, jamais dans le SQL."""
    await _setup(db_pool)
    assert await _titles(db_pool, content_types=["md' OR '1'='1"]) == []


# ── type_slugs & projection ───────────────────────────────────────────────────


async def test_type_slugs_filter(db_pool: asyncpg.Pool, test_workspace: dict) -> None:
    await _setup(db_pool)
    assert (await query_documents(db_pool, _WS, _spec(type_slugs=["task"]))).total == 4
    assert (await query_documents(db_pool, _WS, _spec(type_slugs=["subtask"]))).total == 1


async def test_projection_limits_properties(db_pool: asyncpg.Pool, test_workspace: dict) -> None:
    await _setup(db_pool)
    page = await query_documents(db_pool, _WS, _spec(type_slugs=["task"], projection=["statut"]))
    for o in page.objects:
        assert {p.prop_slug for p in o.properties} <= {"statut"}


# ── Validation & sécurité ─────────────────────────────────────────────────────


async def test_invalid_operator_for_type(db_pool: asyncpg.Pool, test_workspace: dict) -> None:
    await _setup(db_pool)
    with pytest.raises(HTTPException) as exc:
        await query_documents(
            db_pool, _WS, _spec(filters=[FilterClause(prop="priorite", op="contains", value="5")])
        )
    assert exc.value.status_code == 422
    assert "contains" in str(exc.value.detail)


async def test_unknown_property(db_pool: asyncpg.Pool, test_workspace: dict) -> None:
    await _setup(db_pool)
    with pytest.raises(HTTPException) as exc:
        await query_documents(
            db_pool, _WS, _spec(filters=[FilterClause(prop="nope", op="eq", value="x")])
        )
    assert exc.value.status_code == 422


async def test_injection_is_inert(db_pool: asyncpg.Pool, test_workspace: dict) -> None:
    await _setup(db_pool)
    payload = "'; DROP TABLE document; --"
    page = await query_documents(
        db_pool,
        _WS,
        _spec(filters=[FilterClause(prop="titre_court", op="contains", value=payload)]),
    )
    assert page.total == 0
    # La table est intacte : les 4 tasks + 1 subtask sont toujours là.
    remaining: int = await db_pool.fetchval(
        "SELECT count(*) FROM document d JOIN data_block b ON b.id=d.data_block_ref "
        "WHERE b.slug='tasks'"
    )
    assert remaining == 5


async def test_page_size_bounded_at_construction() -> None:
    with pytest.raises(ValidationError):
        QuerySpec(workspace_slug=_WS, block_slug="tasks", page_size=101)
    with pytest.raises(ValidationError):
        QuerySpec(workspace_slug=_WS, block_slug="tasks", page=0)
