"""Un document de vue (is_list_view) est invisible de tout listage/comptage d'objets (T3)."""

from __future__ import annotations

import uuid

import asyncpg

from docflow.blocks import service as blocks_service
from docflow.documents import block_ops, block_query, block_tree
from docflow.schemas.query import QuerySpec

_WS = "test-ws"


async def _seed_object_and_view(pool: asyncpg.Pool, block: dict[str, object]) -> None:
    """Un objet ordinaire + une vue (is_list_view) dans le même bloc."""
    wk: uuid.UUID = await pool.fetchval(
        "SELECT workspace_technical_key FROM workspace WHERE slug=$1", _WS
    )
    await pool.execute(
        "INSERT INTO document (title, type, functional_type_ref, workspace_technical_key, "
        "data_block_ref) VALUES ('Obj', 'md', $1, $2, $3)",
        block["type_id"],
        wk,
        block["id"],
    )
    await pool.execute(
        "INSERT INTO document (title, type, functional_type_ref, workspace_technical_key, "
        "data_block_ref, is_list_view) VALUES ('Vue', 'list-view', NULL, $1, $2, true)",
        wk,
        block["id"],
    )


async def test_documents_count_exclut_les_vues(
    db_pool: asyncpg.Pool, test_block: dict[str, object]
) -> None:
    await _seed_object_and_view(db_pool, test_block)
    blocks = await blocks_service.list_blocks(db_pool, _WS)
    row = next(b for b in blocks if b.slug == test_block["slug"])
    assert row.documents_count == 1


async def test_query_documents_exclut_les_vues(
    db_pool: asyncpg.Pool, test_block: dict[str, object]
) -> None:
    await _seed_object_and_view(db_pool, test_block)
    spec = QuerySpec(workspace_slug=_WS, block_slug=str(test_block["slug"]))
    page = await block_query.query_documents(db_pool, _WS, spec)
    assert page.total == 1
    assert [o.title for o in page.objects] == ["Obj"]


async def test_list_block_objects_exclut_les_vues(
    db_pool: asyncpg.Pool, test_block: dict[str, object]
) -> None:
    await _seed_object_and_view(db_pool, test_block)
    page = await block_query.list_block_objects(db_pool, _WS, str(test_block["slug"]))
    assert page.total == 1
    assert [o.title for o in page.objects] == ["Obj"]


async def test_list_block_tree_exclut_les_vues(
    db_pool: asyncpg.Pool, test_block: dict[str, object]
) -> None:
    await _seed_object_and_view(db_pool, test_block)
    page = await block_tree.list_block_tree(db_pool, _WS, str(test_block["slug"]))
    assert page.total == 1
    assert [r.title for r in page.roots] == ["Obj"]


async def test_list_block_documents_exclut_les_vues(
    db_pool: asyncpg.Pool, test_block: dict[str, object]
) -> None:
    await _seed_object_and_view(db_pool, test_block)
    docs = await block_ops.list_block_documents(db_pool, _WS, str(test_block["slug"]))
    assert [d.title for d in docs] == ["Obj"]


async def test_facettes_excluent_les_vues(
    db_pool: asyncpg.Pool, test_block: dict[str, object]
) -> None:
    await _seed_object_and_view(db_pool, test_block)
    cts = await blocks_service.list_present_content_types(db_pool, _WS, str(test_block["slug"]))
    assert "list-view" not in cts and "md" in cts
    slugs = await blocks_service.list_present_type_slugs(db_pool, _WS, str(test_block["slug"]))
    assert slugs == ["root-type"]


async def test_cascade_count_exclut_les_vues(
    db_pool: asyncpg.Pool, test_block: dict[str, object]
) -> None:
    await _seed_object_and_view(db_pool, test_block)
    counts = await blocks_service.count_block_dependents(db_pool, _WS, str(test_block["slug"]))
    assert counts["documents"] == 1


async def test_saved_view_run_exclut_les_vues(
    db_pool: asyncpg.Pool, test_block: dict[str, object]
) -> None:
    """Le moteur des vues enregistrées (saved_view) ne renvoie pas les vues de liste."""
    from docflow.views.service import resolve_view

    await _seed_object_and_view(db_pool, test_block)
    wk = await db_pool.fetchval("SELECT workspace_technical_key FROM workspace WHERE slug=$1", _WS)
    await db_pool.execute(
        "INSERT INTO saved_view "
        "(workspace_technical_key, bloc_ref, owner_ref, slug, label, layout) "
        "VALUES ($1, $2, NULL, 'sv', 'SV', 'table')",
        wk,
        test_block["id"],
    )
    res = await resolve_view(db_pool, _WS, "sv", uuid.uuid4())
    assert [r.title for r in res.rows] == ["Obj"]


async def test_search_documents_exclut_les_vues(
    db_pool: asyncpg.Pool, test_block: dict[str, object]
) -> None:
    from docflow.references import service as refs

    await _seed_object_and_view(db_pool, test_block)
    found = await refs.search_documents(db_pool, _WS, "Vue", 10)
    assert all(r.title != "Vue" for r in found)


async def test_search_global_exclut_les_vues(
    db_pool: asyncpg.Pool, test_block: dict[str, object]
) -> None:
    from docflow.references import service as refs

    await _seed_object_and_view(db_pool, test_block)
    found = await refs.search_documents_global(db_pool, "Vue", 10, allowed_ws=None)
    assert all(r.title != "Vue" for r in found)


async def test_set_block_exposed_nexpose_pas_les_vues(
    db_pool: asyncpg.Pool, test_block: dict[str, object]
) -> None:
    await _seed_object_and_view(db_pool, test_block)
    await blocks_service.set_block_exposed(db_pool, _WS, str(test_block["slug"]), True)
    view_exposed = await db_pool.fetchval(
        "SELECT exposed FROM document WHERE data_block_ref = $1 AND is_list_view",
        test_block["id"],
    )
    assert view_exposed is False
