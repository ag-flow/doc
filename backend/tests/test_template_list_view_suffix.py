"""Une vue déposée par le template n'est jamais prise pour une vue faite main
(ticket T5, revue lot 4b).

Un dépôt peut être suffixé : `backlog`, pris ailleurs dans le workspace, est
déposé sous `backlog-2`. Une autre vue du même template dont le slug propre est
`backlog-2` ne doit pas y voir une vue faite main : les documents qui portent une
trace de dépôt de CE template dans ce bloc ne comptent jamais dans les contrôles
de collision — au plan comme juste avant d'écrire.
"""

from __future__ import annotations

import pathlib
import uuid

import asyncpg

from docflow.templates.bundle import TemplateBundle
from tests.list_view_helpers import (
    add_root_doc,
    delete_doc,
    import_bundle,
    install_with_blocks,
    manual_view,
    plan_of,
    trace,
    variant,
    views_in,
)

_BIS = "name: Backlog bis\nlevels:\n  - in: [epic]\n"


async def _backlog_taken_elsewhere(pool: asyncpg.Pool, lib: pathlib.Path) -> None:
    """Blocs `epics` et `docs` ; un document racine `backlog` dans `docs`."""
    await install_with_blocks(pool, lib)
    await add_root_doc(pool, "docs", "backlog")


def _both(lib: pathlib.Path, version: int) -> TemplateBundle:
    return variant(
        lib, version=version, list_views=["backlog", "backlog-2"], extra={"backlog-2": _BIS}
    )


def _slugs(report: object) -> dict[str, str | None]:
    return {i.view: i.document_slug for i in report.list_view_plan}  # type: ignore[attr-defined]


async def test_les_deux_vues_sont_deposees_sous_des_slugs_distincts(
    db_pool: asyncpg.Pool, tlv_ws: uuid.UUID, views_lib: pathlib.Path
) -> None:
    await _backlog_taken_elsewhere(db_pool, views_lib)
    bundle = _both(views_lib, 2)

    dry = await import_bundle(db_pool, bundle, dry_run=True)
    report = await import_bundle(db_pool, bundle)

    expected = {
        ("epics", "backlog"): ("deposit", "deposited"),
        ("epics", "backlog-2"): ("deposit", "deposited"),
    }
    assert plan_of(dry) == plan_of(report) == expected
    assert _slugs(dry) == _slugs(report) == {"backlog": "backlog-2", "backlog-2": "backlog-2-2"}
    views = await views_in(db_pool, "epics")
    assert sorted(v["title"] for v in views) == ["Backlog", "Backlog bis"]
    traced = {(await trace(db_pool, "epics", s))["document_ref"] for s in ("backlog", "backlog-2")}
    assert traced == {v["id"] for v in views}


async def test_nouvelle_version_qui_cite_le_slug_d_un_depot_suffixe(
    db_pool: asyncpg.Pool, tlv_ws: uuid.UUID, views_lib: pathlib.Path
) -> None:
    await _backlog_taken_elsewhere(db_pool, views_lib)
    await import_bundle(db_pool, variant(views_lib, version=2, list_views=["backlog"]))
    assert [v["slug"] for v in await views_in(db_pool, "epics")] == ["backlog-2"]

    report = await import_bundle(db_pool, _both(views_lib, 3))

    assert plan_of(report)[("epics", "backlog-2")] == ("deposit", "deposited")
    assert [v["slug"] for v in await views_in(db_pool, "epics")] == ["backlog-2", "backlog-2-2"]


async def test_vue_supprimee_remise_meme_si_un_depot_porte_son_slug(
    db_pool: asyncpg.Pool, tlv_ws: uuid.UUID, views_lib: pathlib.Path
) -> None:
    await _backlog_taken_elsewhere(db_pool, views_lib)
    bundle = _both(views_lib, 2)
    await import_bundle(db_pool, bundle)
    await delete_doc(db_pool, (await trace(db_pool, "epics", "backlog-2"))["document_ref"])

    report = await import_bundle(db_pool, bundle)

    assert plan_of(report)[("epics", "backlog-2")] == ("ask_restore", "restored")
    assert sorted(v["title"] for v in await views_in(db_pool, "epics")) == [
        "Backlog",
        "Backlog bis",
    ]


async def test_une_vraie_vue_faite_main_reste_ecartee(
    db_pool: asyncpg.Pool, tlv_ws: uuid.UUID, views_lib: pathlib.Path
) -> None:
    await install_with_blocks(db_pool, views_lib)
    hand = await manual_view(db_pool, "epics", "backlog-2", _BIS)

    report = await import_bundle(db_pool, _both(views_lib, 2))

    assert plan_of(report)[("epics", "backlog-2")] == ("skipped_manual", "none")
    assert hand in {v["id"] for v in await views_in(db_pool, "epics")}
