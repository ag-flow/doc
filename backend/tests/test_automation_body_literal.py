"""Un automate envoie le texte du document TEL QU'IL EST (bug f4272306).

Un document qui cite une variable d'automate (`{event.blockSlug}`, `{doc_url}`…)
arrivait chez le destinataire avec la valeur à la place de la citation : le
corpus RAG indexait une recette fausse. Le texte d'une référence de secret
cité dans un document doit, lui aussi, partir littéral — jamais résolu.
"""

from __future__ import annotations

import json
import uuid
from typing import Any

import asyncpg
import pytest

from docflow.automations import worker
from tests.automation_helpers import mk_ws_doc

_UPDATED = "docflow.document.updated.v1"
_SECRET_REF = "${secret://11111111-2222-3333-4444-555555555555}"
_HMAC_REF = "${hmac://66666666-7777-8888-9999-000000000000}"

# Toutes les variables qu'un automate sait remplacer, citées dans le texte.
_CITED = (
    "{id_document} {title} {content} {doc_type} {doc_url} {event.code} "
    "{event.documentId} {event.workspaceSlug} {event.blockSlug} "
    "{event.functionalTypeSlug} {event.version} "
    f"{_SECRET_REF} {_HMAC_REF}"
)
_TEMPLATE = {
    "id": "{id_document}",
    "title": "{title}",
    "content": "{content}",
    "type": "{doc_type}",
    "url": "{doc_url}",
    "code": "{event.code}",
    "ws": "{event.workspaceSlug}",
    "bloc": "{event.blockSlug}",
    "ftype": "{event.functionalTypeSlug}",
    "v": "{event.version}",
}

_SENT: list[dict[str, Any]] = []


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
        _SENT.append({"headers": dict(headers or {}), "body": content.decode()})
        return _FakeResp()


class _Settings:
    public_base_url = "https://doc.example"


@pytest.fixture(autouse=True)
def _http(monkeypatch: pytest.MonkeyPatch) -> None:
    _SENT.clear()
    monkeypatch.setattr(worker.httpx, "AsyncClient", _FakeClient)

    async def _noop(url: str) -> None:
        return None

    async def _resolve(secret_ref: str, **k: Any) -> str:
        return "VALEUR-DU-SECRET"

    monkeypatch.setattr(worker, "validate_public_url", _noop)
    monkeypatch.setattr(worker, "resolve_secret", _resolve)


async def _citing_doc(pool: asyncpg.Pool, title: str) -> tuple[uuid.UUID, str, uuid.UUID]:
    wk, slug, doc_id = await mk_ws_doc(pool)
    await pool.execute("UPDATE document SET title = $2 WHERE doc_technical_key = $1", doc_id, title)
    await pool.execute(
        "UPDATE document_version SET title = $2, content = $3 WHERE document_ref = $1",
        doc_id,
        title,
        _CITED,
    )
    await pool.execute(
        "INSERT INTO document_event (workspace_technical_key, document_ref, event_code, business) "
        "VALUES ($1, $2, $3, $4::jsonb)",
        wk,
        doc_id,
        _UPDATED,
        json.dumps({"documentId": str(doc_id), "workspaceSlug": slug, "version": 1}),
    )
    return wk, slug, doc_id


async def _automation(pool: asyncpg.Pool, wk: uuid.UUID) -> asyncpg.Record:
    auto_id = await pool.fetchval(
        "INSERT INTO automation (workspace_technical_key, label, active, event_codes, "
        "delay_minutes, url, http_method, body_template) "
        "VALUES ($1, 'RAG', true, $2, 0, 'https://rag.example/index', 'POST', $3) RETURNING id",
        wk,
        [_UPDATED],
        json.dumps(_TEMPLATE),
    )
    await pool.execute(
        "INSERT INTO automation_workspace (automation_ref, workspace_technical_key) "
        "VALUES ($1, $2)",
        auto_id,
        wk,
    )
    await pool.execute(
        "INSERT INTO automation_header (automation_ref, name, secret_ref) "
        "VALUES ($1, 'Authorization', $2)",
        auto_id,
        _SECRET_REF,
    )
    row: asyncpg.Record = await pool.fetchrow(
        "SELECT id, workspace_technical_key, event_codes, block_slugs, block_templates, "
        "stop_chain, functional_type_slugs, delay_minutes, url, http_method, body_template, "
        "precheck, force_obo FROM automation WHERE id = $1",
        auto_id,
    )
    return row


async def test_le_texte_et_le_titre_partent_tels_quels(db_pool: asyncpg.Pool) -> None:
    wk, slug, doc_id = await _citing_doc(db_pool, title="Voir {event.blockSlug}")
    automation = await _automation(db_pool, wk)

    await worker.run_tick(db_pool, automation, _Settings())

    assert len(_SENT) == 1
    body = json.loads(_SENT[0]["body"])
    assert body["content"] == _CITED
    assert body["title"] == "Voir {event.blockSlug}"
    # Les emplacements du GABARIT, eux, sont bien remplacés.
    assert body["bloc"] == "b"
    assert body["url"] == f"https://doc.example/ws/{slug}/blocs/b/documents/{doc_id}"


async def test_une_reference_de_secret_citee_part_litterale(db_pool: asyncpg.Pool) -> None:
    wk, _slug, _doc_id = await _citing_doc(db_pool, title="Titre")
    automation = await _automation(db_pool, wk)

    await worker.run_tick(db_pool, automation, _Settings())

    sent = _SENT[0]
    # Le secret a bien été résolu… pour l'en-tête, et seulement là.
    assert sent["headers"]["Authorization"] == "VALEUR-DU-SECRET"
    assert "VALEUR-DU-SECRET" not in sent["body"]
    content = json.loads(sent["body"])["content"]
    assert _SECRET_REF in content
    assert _HMAC_REF in content
