"""Surface MCP des vues de liste (épic Vues de liste, T5)."""

from __future__ import annotations

import json

import asyncpg

from docflow.mcp.server import _create_list_view, _list_block_tree, _list_block_views

_WS = "test-ws"
_VALID = "name: V\nlevels:\n  - in: [root-type]\n"
_INVALID = "name: V\nlevels:\n  - in: [nexistepas]\n"


def _data(res: list) -> dict | list:  # type: ignore[type-arg]
    return json.loads(res[0].text)


async def test_mcp_cree_et_liste_une_vue(
    db_pool: asyncpg.Pool, test_block: dict[str, object]
) -> None:
    blk = str(test_block["slug"])
    created = _data(
        await _create_list_view(
            db_pool, {"workspace_slug": _WS, "block_slug": blk, "title": "V", "content": _VALID}
        )
    )
    assert isinstance(created, dict) and created["title"] == "V" and "id" in created
    listed = _data(await _list_block_views(db_pool, {"workspace_slug": _WS, "block_slug": blk}))
    assert [v["title"] for v in listed] == ["V"]  # type: ignore[union-attr]


async def test_mcp_vue_absente_des_outils_objets(
    db_pool: asyncpg.Pool, test_block: dict[str, object]
) -> None:
    blk = str(test_block["slug"])
    await _create_list_view(
        db_pool, {"workspace_slug": _WS, "block_slug": blk, "title": "V", "content": _VALID}
    )
    tree = _data(await _list_block_tree(db_pool, {"workspace_slug": _WS, "block_slug": blk}))
    assert tree["roots"] == [] and tree["total"] == 0  # type: ignore[call-overload,index]


async def test_mcp_create_invalide_est_erreur(
    db_pool: asyncpg.Pool, test_block: dict[str, object]
) -> None:
    out = _data(
        await _create_list_view(
            db_pool,
            {
                "workspace_slug": _WS,
                "block_slug": str(test_block["slug"]),
                "title": "V",
                "content": _INVALID,
            },
        )
    )
    assert isinstance(out, dict) and "error_code" in out
