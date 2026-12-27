"""`{doc_url}` envoyé par un automate : une base stable, jamais locale (bug 8e223a14).

Le lien dépend de la configuration de l'instance, ou à défaut de la dernière
adresse publique vue — jamais de la dernière requête reçue. Sans adresse connue,
le lien part VIDE et le journal le dit : un chemin relatif fait refuser tout le
document par ragflow (422), un lien vide non.
"""

from __future__ import annotations

import json
import uuid
from typing import Any

import asyncpg
import pytest
from structlog.testing import capture_logs

from docflow.automations import worker
from docflow.config import base_url
from tests.automation_helpers import mk_ws_doc

_UPDATED = "docflow.document.updated.v1"
_SENT: list[str] = []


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

    async def request(
        self, method: str, url: str, headers: Any = None, content: Any = None
    ) -> _FakeResp:
        _SENT.append(json.loads(content.decode())["source_url"])
        return _FakeResp()


class _NotConfigured:
    public_base_url = None
    preview_base_url = None


class _Configured:
    public_base_url = "https://doc.example/"
    preview_base_url = None


@pytest.fixture(autouse=True)
def _http(monkeypatch: pytest.MonkeyPatch) -> None:
    _SENT.clear()
    monkeypatch.setattr(worker.httpx, "AsyncClient", _FakeClient)
    monkeypatch.setattr(base_url, "_public_base_url", None)

    async def _noop(url: str) -> None:
        return None

    monkeypatch.setattr(worker, "validate_public_url", _noop)


def _healthcheck() -> None:
    """Ce que fait le healthcheck du conteneur : une requête locale, sans proxy."""
    token = base_url.observe_request({"host": "localhost:8080"}, "http", _NotConfigured())
    base_url.end_request(token)


async def _event(pool: asyncpg.Pool, wk: uuid.UUID, doc_id: uuid.UUID) -> None:
    await pool.execute(
        "INSERT INTO document_event (workspace_technical_key, document_ref, event_code, business) "
        "VALUES ($1, $2, $3, '{}'::jsonb)",
        wk,
        doc_id,
        _UPDATED,
    )


async def _automation(pool: asyncpg.Pool, wk: uuid.UUID) -> asyncpg.Record:
    auto_id = await pool.fetchval(
        "INSERT INTO automation (workspace_technical_key, label, active, event_codes, "
        "delay_minutes, url, http_method, body_template) "
        "VALUES ($1, 'RAG', true, $2, 0, 'https://rag.example/index', 'POST', $3) RETURNING id",
        wk,
        [_UPDATED],
        json.dumps({"source_url": "{doc_url}"}),
    )
    await pool.execute(
        "INSERT INTO automation_workspace (automation_ref, workspace_technical_key) "
        "VALUES ($1, $2)",
        auto_id,
        wk,
    )
    row: asyncpg.Record = await pool.fetchrow(
        "SELECT id, workspace_technical_key, event_codes, block_slugs, block_templates, "
        "stop_chain, functional_type_slugs, delay_minutes, url, http_method, body_template, "
        "precheck, force_obo FROM automation WHERE id = $1",
        auto_id,
    )
    return row


async def test_une_requete_locale_entre_deux_events_ne_change_pas_la_base(
    db_pool: asyncpg.Pool,
) -> None:
    wk, slug, doc_id = await mk_ws_doc(db_pool)
    automation = await _automation(db_pool, wk)
    token = base_url.observe_request(
        {"x-forwarded-proto": "https", "x-forwarded-host": "doc.yoops.org"},
        "http",
        _NotConfigured(),
    )
    base_url.end_request(token)

    await _event(db_pool, wk, doc_id)
    await worker.run_tick(db_pool, automation, _NotConfigured())
    _healthcheck()
    await _event(db_pool, wk, doc_id)
    await worker.run_tick(db_pool, automation, _NotConfigured())

    expected = f"https://doc.yoops.org/ws/{slug}/blocs/b/documents/{doc_id}"
    assert _SENT == [expected, expected]


async def test_la_base_configuree_prime_et_ne_double_pas_la_barre(db_pool: asyncpg.Pool) -> None:
    wk, slug, doc_id = await mk_ws_doc(db_pool)
    automation = await _automation(db_pool, wk)
    _healthcheck()
    await _event(db_pool, wk, doc_id)

    await worker.run_tick(db_pool, automation, _Configured())

    assert _SENT == [f"https://doc.example/ws/{slug}/blocs/b/documents/{doc_id}"]


async def test_sans_adresse_connue_le_lien_est_vide_et_le_journal_le_dit(
    db_pool: asyncpg.Pool,
) -> None:
    wk, _, doc_id = await mk_ws_doc(db_pool)
    automation = await _automation(db_pool, wk)
    _healthcheck()
    await _event(db_pool, wk, doc_id)
    await _event(db_pool, wk, doc_id)

    with capture_logs() as journal:
        await worker.run_tick(db_pool, automation, _NotConfigured())

    # L'envoi PART (lien vide, corps JSON valide) : l'indexation continue.
    assert _SENT == ["", ""]
    assert not [e for e in journal if "unresolved" in e.get("event", "")]
    warnings = [e for e in journal if e.get("event") == "automation_doc_url_empty"]
    assert len(warnings) == 1, "une ligne par tick, pas une par event"
    assert warnings[0]["log_level"] == "warning"
    assert warnings[0]["automation_id"] == str(automation["id"])
    assert "PUBLIC_BASE_URL" in warnings[0]["hint"]
