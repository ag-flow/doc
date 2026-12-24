"""Debounce des automates : le délai se compte depuis la dernière MODIFICATION.

Un push manuel (« Push events ») écrit un event `refreshed` qui ne modifie pas
le document. Compté comme une modification, il rendait « chaud » chaque document
poussé et repoussait l'appel de tout le délai, même pour un document intact
depuis des jours. Une modification réelle récente, elle, doit toujours retenir
l'appel jusqu'à la fin de SON délai.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

import asyncpg
import pytest
from structlog.testing import capture_logs

from docflow.automations import service as auto_svc
from docflow.automations import worker
from docflow.events import catalog
from docflow.schemas.automations import AutomationCreate
from tests.automation_helpers import mk_ws_doc

_REFRESHED = "docflow.document.refreshed.v1"
_UPDATED = "docflow.document.updated.v1"
_DELAY = 10

_CALLS: list[str] = []


class _FakeResp:
    status_code = 200
    is_success = True
    text = '{"ok": true}'


class _FakeClient:
    def __init__(self, *a: Any, **k: Any) -> None:
        pass

    async def __aenter__(self) -> _FakeClient:
        return self

    async def __aexit__(self, *a: Any) -> bool:
        return False

    async def request(self, method: str, url: str, **k: Any) -> _FakeResp:
        _CALLS.append(url)
        return _FakeResp()


class _Settings:
    public_base_url = "https://doc.example"


@pytest.fixture(autouse=True)
def _http(monkeypatch: pytest.MonkeyPatch) -> None:
    _CALLS.clear()
    monkeypatch.setattr(worker.httpx, "AsyncClient", _FakeClient)

    async def _noop(url: str) -> None:
        return None

    monkeypatch.setattr(worker, "validate_public_url", _noop)


async def _modified(pool: asyncpg.Pool, wk: uuid.UUID, doc_id: uuid.UUID, ago: int) -> datetime:
    """Une modification réelle du document il y a `ago` minutes ; rend son instant."""
    occurred: datetime = await pool.fetchval(
        "INSERT INTO document_event (workspace_technical_key, document_ref, event_code, "
        "business, occurred_at) "
        "VALUES ($1, $2, $3, '{}'::jsonb, now() - ($4 || ' minutes')::interval) "
        "RETURNING occurred_at",
        wk,
        doc_id,
        _UPDATED,
        str(ago),
    )
    return occurred


async def _refresh_automation(pool: asyncpg.Pool, slug: str) -> asyncpg.Record:
    """Automate abonné aux push, avec debounce, chargé comme le charge le worker."""
    auto = await auto_svc.create_automation(
        pool,
        slug,
        AutomationCreate(
            label="Rag",
            event_codes=[_REFRESHED],
            workspace_slugs=[slug],
            delay_minutes=_DELAY,
            url="https://rag.example/index",
            http_method="POST",
        ),
    )
    row: asyncpg.Record = await pool.fetchrow(
        "SELECT id, workspace_technical_key, event_codes, block_slugs, block_templates, "
        "stop_chain, functional_type_slugs, delay_minutes, url, http_method, body_template, "
        "precheck, force_obo FROM automation WHERE id = $1",
        auto.id,
    )
    return row


async def _deferred_until(pool: asyncpg.Pool, slug: str, auto_id: uuid.UUID) -> datetime | None:
    listed = await auto_svc.list_automations(pool, slug)
    return next(a for a in listed if a.id == auto_id).deferred_until


async def test_un_push_sur_un_document_stable_part_au_premier_tick(db_pool: asyncpg.Pool) -> None:
    wk, slug, doc_id = await mk_ws_doc(db_pool)
    await _modified(db_pool, wk, doc_id, ago=60)
    automation = await _refresh_automation(db_pool, slug)

    await auto_svc.push_update_events(db_pool, [{"workspace_slug": slug}])
    # L'écran n'annonce aucune attente : rien ne retient l'event.
    assert await _deferred_until(db_pool, slug, automation["id"]) is None

    await worker.run_tick(db_pool, automation, _Settings())
    assert _CALLS == ["https://rag.example/index"]


async def test_un_push_apres_une_modification_recente_attend_la_fin_de_son_delai(
    db_pool: asyncpg.Pool,
) -> None:
    wk, slug, doc_id = await mk_ws_doc(db_pool)
    modified_at = await _modified(db_pool, wk, doc_id, ago=4)
    automation = await _refresh_automation(db_pool, slug)
    expected = await db_pool.fetchval(
        "SELECT $1::timestamptz + ($2 || ' minutes')::interval", modified_at, str(_DELAY)
    )

    await auto_svc.push_update_events(db_pool, [{"workspace_slug": slug}])
    with capture_logs() as journal:
        await worker.run_tick(db_pool, automation, _Settings())

    assert _CALLS == []
    # La reprise suit la MODIFICATION, pas l'instant du push : l'écran et le
    # journal disent la même chose.
    assert await _deferred_until(db_pool, slug, automation["id"]) == expected
    reports = [e for e in journal if e.get("event") == "automation_tick_deferred"]
    assert [r["resume_at"] for r in reports] == [expected.isoformat()]


async def test_un_push_ne_retient_pas_un_document_jamais_modifie(db_pool: asyncpg.Pool) -> None:
    _wk, slug, _doc_id = await mk_ws_doc(db_pool)
    automation = await _refresh_automation(db_pool, slug)

    await auto_svc.push_update_events(db_pool, [{"workspace_slug": slug}])
    await auto_svc.push_update_events(db_pool, [{"workspace_slug": slug}])
    await worker.run_tick(db_pool, automation, _Settings())

    # Deux push successifs : le second n'est pas une modification non plus.
    assert len(_CALLS) == 2


def test_seul_le_rafraichissement_ne_modifie_pas_le_document() -> None:
    assert catalog.non_modifying_codes() == [_REFRESHED]
