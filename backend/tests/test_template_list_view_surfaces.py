"""Surfaces REST et MCP de l'import avec vues de liste (ticket T5, lot 1).

Contrat : `list_view_decisions` en entrée, `list_view_plan` en sortie, refus 422 /
`invalid` qui nomment le fichier de vue à corriger ou la réponse inadaptée.
"""

from __future__ import annotations

import asyncio
import json
import pathlib
import uuid
from types import SimpleNamespace

import asyncpg
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from pydantic import ValidationError

import docflow.templates.router as tr
from docflow.app import app
from docflow.list_views import service as lv_svc
from docflow.mcp.server import _TOOLS, _import_template
from docflow.templates import catalog
from tests.list_view_helpers import WS, edit_view, import_bundle, raw_block, variant, views_in


class _FakeRequest:
    def __init__(self, pool: asyncpg.Pool) -> None:
        self.app = SimpleNamespace(state=SimpleNamespace(pool=pool))
        self.state = SimpleNamespace()


@pytest.fixture()
def installed(views_lib: pathlib.Path, monkeypatch: pytest.MonkeyPatch) -> pathlib.Path:
    monkeypatch.setattr(tr, "_TEMPLATES_DIR", views_lib)
    monkeypatch.setattr(catalog, "TEMPLATES_DIR", views_lib)
    return views_lib


async def _with_blocks(pool: asyncpg.Pool, lib: pathlib.Path) -> None:
    await import_bundle(pool, variant(lib, version=1, list_views=[]))
    await raw_block(pool, "epics", "epic")
    await raw_block(pool, "docs", "section")
    variant(lib, version=2)  # la version installée sur le serveur cite les deux vues


def _mcp(res: list) -> dict:  # type: ignore[type-arg]
    return json.loads(res[0].text)  # type: ignore[no-any-return]


# ── REST ────────────────────────────────────────────────────────────────────


async def test_rest_dry_run_puis_import_avec_reponses(
    db_pool: asyncpg.Pool, tlv_ws: uuid.UUID, installed: pathlib.Path
) -> None:
    await _with_blocks(db_pool, installed)
    req = _FakeRequest(db_pool)
    dry = await tr.import_template(  # type: ignore[arg-type]
        WS, tr.ImportTemplateIn(template="vues-demo", dry_run=True), req
    )
    assert [(p.block, p.view, p.plan, p.action) for p in dry.list_view_plan] == [
        ("docs", "documentation", "deposit", "deposited"),
        ("epics", "backlog", "deposit", "deposited"),
    ]
    assert await views_in(db_pool, "epics") == []
    out = await tr.import_template(WS, tr.ImportTemplateIn(template="vues-demo"), req)  # type: ignore[arg-type]
    assert out.applied and {p.action for p in out.list_view_plan} == {"deposited"}
    await edit_view(db_pool, "epics", "backlog", "name: B2\nlevels:\n  - in: [epic]\n")
    body = tr.ImportTemplateIn(
        template="vues-demo", list_view_decisions={"epics": {"backlog": "overwrite"}}
    )
    again = await tr.import_template(WS, body, req)  # type: ignore[arg-type]
    by_view = {p.view: p for p in again.list_view_plan}
    assert (by_view["backlog"].plan, by_view["backlog"].action) == ("ask_overwrite", "overwritten")
    assert by_view["backlog"].locally_modified is True


def test_rest_decision_hors_vocabulaire_refusee_par_le_dto() -> None:
    with pytest.raises(ValidationError):
        tr.ImportTemplateIn(template="t", list_view_decisions={"b": {"v": "ecraser"}})  # type: ignore[dict-item]


async def test_rest_reponse_inadaptee_422(
    db_pool: asyncpg.Pool, tlv_ws: uuid.UUID, installed: pathlib.Path
) -> None:
    await _with_blocks(db_pool, installed)
    body = tr.ImportTemplateIn(
        template="vues-demo", list_view_decisions={"epics": {"backlog": "skip"}}
    )
    with pytest.raises(HTTPException) as exc:
        await tr.import_template(WS, body, _FakeRequest(db_pool))  # type: ignore[arg-type]
    assert exc.value.status_code == 422
    assert exc.value.detail["issues"]  # type: ignore[index]


async def test_rest_vue_manquante_422_nomme_le_fichier(
    db_pool: asyncpg.Pool, tlv_ws: uuid.UUID, installed: pathlib.Path
) -> None:
    (installed / "vues-demo.views" / "documentation.yaml").unlink()
    with pytest.raises(HTTPException) as exc:
        await tr.import_template(  # type: ignore[arg-type]
            WS, tr.ImportTemplateIn(template="vues-demo"), _FakeRequest(db_pool)
        )
    assert exc.value.status_code == 422
    assert exc.value.detail["file"] == "vues-demo.views/documentation.yaml"  # type: ignore[index]
    assert not await db_pool.fetchval(
        "SELECT count(*) FROM functional_type WHERE workspace_technical_key = $1", tlv_ws
    )


def test_rest_contrat_json_de_bout_en_bout(
    monkeypatch: pytest.MonkeyPatch,
    test_schema_url: str,
    clean_admin_users: None,
    views_lib: pathlib.Path,
) -> None:
    """Le corps JSON réel : décisions en entrée, plan en sortie, vues listées après."""
    monkeypatch.setattr(tr, "_TEMPLATES_DIR", views_lib)
    monkeypatch.setattr(catalog, "TEMPLATES_DIR", views_lib)
    monkeypatch.setenv("DATABASE_URL", test_schema_url)
    monkeypatch.setenv("JWT_SECRET", "test_jwt_tlv")

    async def _seed() -> None:
        conn = await asyncpg.connect(test_schema_url)
        try:
            await conn.execute("DELETE FROM workspace WHERE slug = $1", WS)
            await conn.execute("INSERT INTO workspace (slug, label) VALUES ($1, 'TLV')", WS)
        finally:
            await conn.close()

    asyncio.run(_seed())
    with TestClient(app) as client:
        client.post(
            "/api/setup/init-admin",
            json={
                "username": "tlvadmin",
                "email": "tlv@example.com",
                "password": "tlv_pw_12345678",
            },
        )
        client.post("/api/auth/login", json={"username": "tlvadmin", "password": "tlv_pw_12345678"})
        url = f"/api/workspaces/{WS}/templates/import"
        variant(views_lib, version=1, list_views=[])
        assert client.post(url, json={"template": "vues-demo"}).status_code == 200
        r = client.post(
            f"/api/workspaces/{WS}/blocks",
            json={"slug": "epics", "label": "Epics", "functional_type_slug": "epic"},
        )
        assert r.status_code == 201, r.text
        variant(views_lib, version=2)
        bad = client.post(
            url,
            json={"template": "vues-demo", "list_view_decisions": {"epics": {"backlog": "keep"}}},
        )
        assert bad.status_code == 422 and bad.json()["detail"]["issues"]
        r = client.post(url, json={"template": "vues-demo", "list_view_decisions": {}})
        assert r.status_code == 200, r.text
        plan = r.json()["list_view_plan"]
        assert plan == [
            {
                "block": "epics",
                "view": "backlog",
                "plan": "deposit",
                "action": "deposited",
                "decision": None,
                "document_id": plan[0]["document_id"],
                "document_slug": "backlog",
                "locally_modified": None,
                "template_changed": None,
            }
        ]
        listed = client.get(f"/api/workspaces/{WS}/blocks/epics/list-views").json()
        assert [(v["id"], v["title"]) for v in listed] == [(plan[0]["document_id"], "Backlog")]
        client.cookies.clear()

    async def _cleanup() -> None:
        conn = await asyncpg.connect(test_schema_url)
        try:
            await conn.execute("DELETE FROM workspace WHERE slug = $1", WS)
        finally:
            await conn.close()

    asyncio.run(_cleanup())


# ── MCP ─────────────────────────────────────────────────────────────────────


def test_mcp_outil_declare_dry_run_et_decisions() -> None:
    tool = next(t for t in _TOOLS if t.name == "import_template")
    props = tool.inputSchema["properties"]
    assert props["dry_run"]["type"] == "boolean"
    assert props["list_view_decisions"]["type"] == "object"
    assert "list_view_plan" in (tool.description or "")


async def test_mcp_dry_run_puis_decisions(
    db_pool: asyncpg.Pool, tlv_ws: uuid.UUID, installed: pathlib.Path
) -> None:
    await _with_blocks(db_pool, installed)
    args = {"workspace_slug": WS, "template_slug": "vues-demo"}
    dry = _mcp(await _import_template(db_pool, {**args, "dry_run": "true"}))
    assert dry["dry_run"] is True and dry["applied"] is False
    assert {(p["block"], p["plan"]) for p in dry["list_view_plan"]} == {
        ("epics", "deposit"),
        ("docs", "deposit"),
    }
    assert await views_in(db_pool, "epics") == []
    applied = _mcp(await _import_template(db_pool, args))
    assert {p["action"] for p in applied["list_view_plan"]} == {"deposited"}
    doc_id = uuid.UUID((await views_in(db_pool, "epics"))[0]["id"].hex)
    from docflow.documents import service as doc_svc

    await doc_svc.delete_document(db_pool, WS, doc_id)
    skipped = _mcp(
        await _import_template(
            db_pool, {**args, "list_view_decisions": {"epics": {"backlog": "skip"}}}
        )
    )
    assert [p["action"] for p in skipped["list_view_plan"] if p["block"] == "epics"] == ["skipped"]
    assert await views_in(db_pool, "epics") == []


async def test_mcp_decisions_mal_formees_invalid(
    db_pool: asyncpg.Pool, tlv_ws: uuid.UUID, installed: pathlib.Path
) -> None:
    args = {"workspace_slug": WS, "template_slug": "vues-demo"}
    out = _mcp(
        await _import_template(db_pool, {**args, "list_view_decisions": {"b": {"v": "oui"}}})
    )
    assert out["error_code"] == "invalid"


async def test_mcp_reponse_inadaptee_invalid(
    db_pool: asyncpg.Pool, tlv_ws: uuid.UUID, installed: pathlib.Path
) -> None:
    await _with_blocks(db_pool, installed)
    out = _mcp(
        await _import_template(
            db_pool,
            {
                "workspace_slug": WS,
                "template_slug": "vues-demo",
                "list_view_decisions": {"epics": {"backlog": "overwrite"}},
            },
        )
    )
    assert out["error_code"] == "invalid" and out["error_detail"]["issues"]


async def test_mcp_vue_invalide_invalid_et_rien_d_importe(
    db_pool: asyncpg.Pool, tlv_ws: uuid.UUID, installed: pathlib.Path
) -> None:
    (installed / "vues-demo.views" / "backlog.yaml").write_text("name: [cassé\n")
    out = _mcp(
        await _import_template(db_pool, {"workspace_slug": WS, "template_slug": "vues-demo"})
    )
    assert out["error_code"] == "invalid"
    assert out["error_detail"]["file"] == "vues-demo.views/backlog.yaml"
    assert not await db_pool.fetchval(
        "SELECT count(*) FROM functional_type WHERE workspace_technical_key = $1", tlv_ws
    )


# ── Message 409 de T1 (unicité par workspace) ───────────────────────────────


async def test_409_vue_dit_que_l_unicite_est_par_workspace(
    db_pool: asyncpg.Pool, tlv_ws: uuid.UUID, views_lib: pathlib.Path
) -> None:
    await import_bundle(db_pool, variant(views_lib, version=1, list_views=[]))
    await raw_block(db_pool, "epics", "epic")
    await raw_block(db_pool, "autres", "epic")
    content = "name: V\nlevels:\n  - in: [epic]\n"
    await lv_svc.create_block_view(
        db_pool, WS, "epics", lv_svc.ListViewCreate(title="V", slug="v1", content=content), None
    )
    with pytest.raises(HTTPException) as exc:  # même slug, AUTRE bloc
        await lv_svc.create_block_view(
            db_pool,
            WS,
            "autres",
            lv_svc.ListViewCreate(title="V", slug="v1", content=content),
            None,
        )
    assert exc.value.status_code == 409
    assert "workspace" in str(exc.value.detail) and "ce bloc" not in str(exc.value.detail)
