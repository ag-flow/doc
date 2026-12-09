"""La création d'un bloc ne modifie aucun autre bloc (ticket T5, revue lot 4b).

`create_block` avec `template_slug` importe le template dans la transaction de
création : il s'assure que les types existent, ne réécrit la copie des vues au
workspace (I3) que si une version est réellement importée, et ne réconcilie pas
les blocs existants — le bloc créé reçoit ses vues par le dépôt de création.

L'import tourne dans un point de sauvegarde : une erreur avalée (version plus
récente enregistrée entre la lecture et l'enregistrement) l'annule entier, types
et copie compris, sans faire échouer la création du bloc.
"""

from __future__ import annotations

import pathlib
import uuid
from typing import Any

import asyncpg
import pytest
import yaml

from docflow.blocks import service as block_svc
from docflow.schemas.block import DataBlockCreate
from docflow.templates import catalog
from docflow.templates import importer as imp
from tests.list_view_helpers import (
    BUGS_VIEW,
    WS,
    delete_doc,
    import_bundle,
    raw_block,
    trace,
    variant,
    views_in,
)

_DISK_ONLY = "name: Changée sur disque\nlevels:\n  - in: [epic]\n"


@pytest.fixture()
def catalog_lib(views_lib: pathlib.Path, monkeypatch: pytest.MonkeyPatch) -> pathlib.Path:
    """La bibliothèque de test sert de catalogue à `template_slug`."""
    monkeypatch.setattr(catalog, "TEMPLATES_DIR", views_lib)
    return views_lib


async def _create(pool: asyncpg.Pool, slug: str, type_slug: str, **extra: str | None) -> None:
    await block_svc.create_block(
        pool,
        WS,
        DataBlockCreate(slug=slug, label=slug, functional_type_slug=type_slug, **extra),  # type: ignore[arg-type]
    )


async def _from_template(pool: asyncpg.Pool, slug: str) -> None:
    await _create(pool, slug, "epic", template_slug="vues-demo")


async def _count(pool: asyncpg.Pool, table: str, wk: uuid.UUID) -> int:
    n: int = await pool.fetchval(
        f"SELECT count(*) FROM {table} WHERE workspace_technical_key = $1", wk
    )
    return n


async def _version(pool: asyncpg.Pool, wk: uuid.UUID) -> int | None:
    v: int | None = await pool.fetchval(
        "SELECT version FROM workspace_template_import"
        " WHERE workspace_technical_key = $1 AND template = 'vues-demo'",
        wk,
    )
    return v


def _add_type(lib: pathlib.Path) -> None:
    """La version suivante apporte un type de plus (`tache`, sous `epic`)."""
    path = lib / "vues-demo.yaml"
    raw: dict[str, Any] = yaml.safe_load(path.read_text(encoding="utf-8"))
    raw["functional_types"].append({"slug": "tache", "label": "Tâche", "parent": "epic"})
    path.write_text(yaml.safe_dump(raw, allow_unicode=True, sort_keys=False), encoding="utf-8")


# ── Aucun autre bloc touché ─────────────────────────────────────────────────


async def test_vue_supprimee_dans_un_autre_bloc_n_est_pas_remise(
    db_pool: asyncpg.Pool, tlv_ws: uuid.UUID, catalog_lib: pathlib.Path
) -> None:
    await import_bundle(db_pool, variant(catalog_lib, version=1))
    await _create(db_pool, "bloc-a", "epic")
    await _create(db_pool, "bloc-b", "epic")
    await delete_doc(db_pool, (await views_in(db_pool, "bloc-a"))[0]["id"])
    before_b = await views_in(db_pool, "bloc-b")

    await _from_template(db_pool, "bloc-c")  # même version : import no_op

    assert await views_in(db_pool, "bloc-a") == []
    assert (await trace(db_pool, "bloc-a", "backlog"))["document_ref"] is None
    assert await views_in(db_pool, "bloc-b") == before_b
    assert [v["title"] for v in await views_in(db_pool, "bloc-c")] == ["Backlog"]


async def test_nouvelle_version_importee_ne_touche_pas_les_blocs_existants(
    db_pool: asyncpg.Pool, tlv_ws: uuid.UUID, catalog_lib: pathlib.Path
) -> None:
    await import_bundle(db_pool, variant(catalog_lib, version=1))
    await _create(db_pool, "bloc-a", "epic")
    await delete_doc(db_pool, (await views_in(db_pool, "bloc-a"))[0]["id"])
    await _create(db_pool, "bloc-b", "epic")
    before_b = await views_in(db_pool, "bloc-b")
    variant(
        catalog_lib,
        version=2,
        list_views=["backlog", "documentation", "bugs"],
        extra={"bugs": BUGS_VIEW},
    )

    await _from_template(db_pool, "bloc-c")

    assert await views_in(db_pool, "bloc-a") == []  # ni remise, ni vue nouvelle
    assert await views_in(db_pool, "bloc-b") == before_b  # pas de « bugs » ici
    # La copie I3 a suivi la version importée : le bloc créé reçoit la vue nouvelle.
    assert sorted(v["title"] for v in await views_in(db_pool, "bloc-c")) == ["Backlog", "Bugs"]
    assert await _version(db_pool, tlv_ws) == 2


async def test_sans_version_importee_la_copie_du_workspace_reste_telle_quelle(
    db_pool: asyncpg.Pool, tlv_ws: uuid.UUID, catalog_lib: pathlib.Path
) -> None:
    bundle = variant(catalog_lib, version=1)
    await import_bundle(db_pool, bundle)
    (catalog_lib / "vues-demo.views" / "backlog.yaml").write_text(_DISK_ONLY, encoding="utf-8")

    await _from_template(db_pool, "bloc-c")  # même version : rien n'est importé

    assert (await views_in(db_pool, "bloc-c"))[0]["content"] == bundle.views["backlog"].content


# ── Point de sauvegarde : une erreur avalée n'écrit rien de l'import ─────────


async def _installed_v1_then_v2_in_catalog(pool: asyncpg.Pool, lib: pathlib.Path) -> None:
    """Workspace en v1 (types, aucune vue, un bloc existant) ; le catalogue en v2
    (un type et deux vues de plus)."""
    await import_bundle(pool, variant(lib, version=1, list_views=[]))
    await raw_block(pool, "bloc-a", "epic")
    _add_type(lib)
    variant(lib, version=2)


async def _assert_nothing_of_v2(pool: asyncpg.Pool, wk: uuid.UUID) -> None:
    assert not await pool.fetchval(
        "SELECT 1 FROM functional_type WHERE workspace_technical_key = $1 AND slug = 'tache'", wk
    )
    assert await _count(pool, "workspace_template_list_view", wk) == 0  # copie I3
    assert await _count(pool, "template_list_view_deposit", wk) == 0  # traces de dépôt
    assert await views_in(pool, "bloc-a") == []
    assert await views_in(pool, "bloc-c") == []
    assert await _version(pool, wk) == 1


async def test_conflit_de_version_tardif_n_ecrit_rien_de_l_import(
    db_pool: asyncpg.Pool,
    tlv_ws: uuid.UUID,
    catalog_lib: pathlib.Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await _installed_v1_then_v2_in_catalog(db_pool, catalog_lib)

    async def _newer_recorded(*_a: object, **_kw: object) -> bool:
        return False  # un import concurrent a enregistré une version plus récente

    monkeypatch.setattr(imp, "_record_import", _newer_recorded)

    await _from_template(db_pool, "bloc-c")  # la création réussit

    await _assert_nothing_of_v2(db_pool, tlv_ws)


async def test_erreur_avalee_apres_les_ecritures_les_annule_toutes(
    db_pool: asyncpg.Pool,
    tlv_ws: uuid.UUID,
    catalog_lib: pathlib.Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Défense en profondeur : quelle que soit l'étape qui lève l'erreur avalée,
    même après les types et la copie I3, rien de l'import ne reste."""
    await _installed_v1_then_v2_in_catalog(db_pool, catalog_lib)
    real = imp.import_template_views

    async def _late_conflict(*args: Any, **kwargs: Any) -> Any:
        await real(*args, **kwargs)  # types et copie I3 déjà écrits
        raise imp.VersionConflictError("version plus récente enregistrée entre-temps")

    monkeypatch.setattr(imp, "import_template_views", _late_conflict)

    await _from_template(db_pool, "bloc-c")

    await _assert_nothing_of_v2(db_pool, tlv_ws)
