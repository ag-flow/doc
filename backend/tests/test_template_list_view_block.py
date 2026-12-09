"""Dépôt des vues d'un template à la création d'un bloc (ticket T5, décision I2-b).

Toutes voies, avec ou sans `template_slug` ; les vues sont lues dans la copie au
workspace faite à l'import (I3), jamais sur le disque.
"""

from __future__ import annotations

import pathlib
import uuid

import asyncpg
import pytest
from fastapi import HTTPException
from structlog.testing import capture_logs

from docflow.blocks import service as block_svc
from docflow.schemas.block import DataBlockCreate
from docflow.templates import catalog
from tests.list_view_helpers import WS, import_bundle, trace, variant, views_in


async def _create(pool: asyncpg.Pool, slug: str, type_slug: str, **extra: str | None) -> None:
    await block_svc.create_block(
        pool,
        WS,
        DataBlockCreate(slug=slug, label=slug, functional_type_slug=type_slug, **extra),  # type: ignore[arg-type]
    )


async def test_creer_un_bloc_depose_les_vues_qui_le_visent(
    db_pool: asyncpg.Pool, tlv_ws: uuid.UUID, views_lib: pathlib.Path
) -> None:
    await import_bundle(db_pool, variant(views_lib, version=1))
    await _create(db_pool, "epics", "epic")
    await _create(db_pool, "docs", "section")
    await _create(db_pool, "features", "feature", parent_slug="epics")
    assert [(v["slug"], v["title"]) for v in await views_in(db_pool, "epics")] == [
        ("backlog", "Backlog")
    ]
    assert [v["slug"] for v in await views_in(db_pool, "docs")] == ["documentation"]
    assert await views_in(db_pool, "features") == []  # I1 : `feature` ne contient pas `epic`
    assert (await trace(db_pool, "epics", "backlog"))["document_ref"] is not None


async def test_second_bloc_meme_type_slug_suffixe(
    db_pool: asyncpg.Pool, tlv_ws: uuid.UUID, views_lib: pathlib.Path
) -> None:
    await import_bundle(db_pool, variant(views_lib, version=1))
    await _create(db_pool, "epics", "epic")
    await _create(db_pool, "epics-b", "epic")
    assert [v["slug"] for v in await views_in(db_pool, "epics-b")] == ["backlog-2"]


async def test_lit_la_copie_du_workspace_jamais_le_disque(
    db_pool: asyncpg.Pool, tlv_ws: uuid.UUID, views_lib: pathlib.Path
) -> None:
    bundle = variant(views_lib, version=1)
    await import_bundle(db_pool, bundle)
    (views_lib / "vues-demo.views" / "backlog.yaml").write_text(
        "name: Changée sur disque\nlevels:\n  - in: [epic]\n"
    )
    await _create(db_pool, "epics", "epic")
    assert (await views_in(db_pool, "epics"))[0]["content"] == bundle.views["backlog"].content


async def test_template_slug_importe_et_depose_dans_la_meme_transaction(
    db_pool: asyncpg.Pool,
    tlv_ws: uuid.UUID,
    views_lib: pathlib.Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(catalog, "TEMPLATES_DIR", views_lib)
    await _create(db_pool, "epics", "epic", template_slug="vues-demo")
    assert [v["slug"] for v in await views_in(db_pool, "epics")] == ["backlog"]


async def test_echec_de_creation_n_ecrit_ni_import_ni_vue(
    db_pool: asyncpg.Pool,
    tlv_ws: uuid.UUID,
    views_lib: pathlib.Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(catalog, "TEMPLATES_DIR", views_lib)
    with pytest.raises(HTTPException) as exc:  # bloc racine d'un type non racine
        await _create(db_pool, "features", "feature", template_slug="vues-demo")
    assert exc.value.status_code == 422
    for table in ("workspace_template_list_view", "functional_type", "workspace_template_import"):
        assert not await db_pool.fetchval(
            f"SELECT count(*) FROM {table} WHERE workspace_technical_key = $1", tlv_ws
        )


async def test_template_slug_vue_manquante_refuse_la_creation(
    db_pool: asyncpg.Pool,
    tlv_ws: uuid.UUID,
    views_lib: pathlib.Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(catalog, "TEMPLATES_DIR", views_lib)
    (views_lib / "vues-demo.views" / "backlog.yaml").unlink()
    with pytest.raises(HTTPException) as exc:
        await _create(db_pool, "epics", "epic", template_slug="vues-demo")
    assert exc.value.status_code == 422
    assert "vues-demo.views/backlog.yaml" in str(exc.value.detail)


async def test_vue_devenue_invalide_non_deposee_le_bloc_est_cree(
    db_pool: asyncpg.Pool, tlv_ws: uuid.UUID, views_lib: pathlib.Path
) -> None:
    await import_bundle(db_pool, variant(views_lib, version=1))
    # La copie I3 cite une propriété qui n'existe plus dans le workspace.
    await db_pool.execute(
        "UPDATE workspace_template_list_view"
        " SET content = 'name: Backlog\nlevels:\n  - in: [epic]\ncolumns:\n  epic: [disparue]\n'"
        " WHERE view_slug = 'backlog' AND workspace_technical_key = $1",
        tlv_ws,
    )
    with capture_logs() as cap:
        await _create(db_pool, "epics", "epic")
    assert await views_in(db_pool, "epics") == []
    warned = [e for e in cap if e["event"] == "template_list_view_not_deposited"]
    assert warned and warned[0]["view"] == "backlog" and warned[0]["block"] == "epics"
    assert await trace(db_pool, "epics", "backlog") is None


async def test_type_sans_template_aucune_vue(db_pool: asyncpg.Pool, tlv_ws: uuid.UUID) -> None:
    await db_pool.execute(
        "INSERT INTO functional_type (slug, label, workspace_technical_key)"
        " VALUES ('libre', 'Libre', $1)",
        tlv_ws,
    )
    await _create(db_pool, "libres", "libre")
    assert await views_in(db_pool, "libres") == []
