"""Surfaces REST et MCP de l'import qui exige une réponse par question (T5, lot 3b).

Contrat partagé (`templates/list_view_schemas.py`) : drapeau d'entrée
`require_list_view_decisions` (défaut faux) ; refus 422 / `invalid` qui porte
`message`, `issues`, `unanswered` et `list_view_plan`. Sans drapeau : rien ne change.
"""

from __future__ import annotations

import json
import pathlib
import uuid
from types import SimpleNamespace

import asyncpg
import pytest
from fastapi import HTTPException

import docflow.templates.router as tr
from docflow.mcp.server import _TOOLS, _import_template
from docflow.templates import catalog
from docflow.templates.list_view_schemas import DECISIONS_JSON_SCHEMA
from tests.list_view_helpers import WS, install_then_delete, views_in

# ── REST ────────────────────────────────────────────────────────────────────


class _FakeRequest:
    def __init__(self, pool: asyncpg.Pool) -> None:
        self.app = SimpleNamespace(state=SimpleNamespace(pool=pool))
        self.state = SimpleNamespace()


@pytest.fixture()
def installed(views_lib: pathlib.Path, monkeypatch: pytest.MonkeyPatch) -> pathlib.Path:
    monkeypatch.setattr(tr, "_TEMPLATES_DIR", views_lib)
    monkeypatch.setattr(catalog, "TEMPLATES_DIR", views_lib)
    return views_lib


def test_rest_drapeau_optionnel_faux_par_defaut() -> None:
    assert tr.ImportTemplateIn(template="t").require_list_view_decisions is False
    field = tr.ImportTemplateIn.model_fields["require_list_view_decisions"]
    assert field.description and "422" in field.description


async def test_rest_422_questions_sans_reponse_puis_defaut_inchange_sans_drapeau(
    db_pool: asyncpg.Pool, tlv_ws: uuid.UUID, installed: pathlib.Path
) -> None:
    await install_then_delete(db_pool, installed)
    req = _FakeRequest(db_pool)
    strict = tr.ImportTemplateIn(template="vues-demo", require_list_view_decisions=True)
    with pytest.raises(HTTPException) as exc:
        await tr.import_template(WS, strict, req)  # type: ignore[arg-type]
    assert exc.value.status_code == 422
    detail = exc.value.detail
    assert isinstance(detail, dict)
    assert set(detail) == {"message", "issues", "unanswered", "list_view_plan"}
    assert detail["message"] == "questions de vues sans réponse"
    assert detail["unanswered"] == [{"block": "epics", "view": "backlog", "plan": "ask_restore"}]
    rows = {(p["block"], p["view"]): p for p in detail["list_view_plan"]}
    assert rows[("epics", "backlog")]["plan"] == "ask_restore"
    assert rows[("epics", "backlog")]["action"] == "none"
    assert rows[("docs", "documentation")]["plan"] == "unchanged"
    json.dumps(detail)  # le corps part tel quel en JSON
    assert await views_in(db_pool, "epics") == []
    # Sans le drapeau : le comportement prévu par le ticket, inchangé.
    out = await tr.import_template(WS, tr.ImportTemplateIn(template="vues-demo"), req)  # type: ignore[arg-type]
    assert {p.view: p.action for p in out.list_view_plan if p.block == "epics"} == {
        "backlog": "restored"
    }


async def test_rest_reponse_inadaptee_sans_drapeau_forme_inchangee(
    db_pool: asyncpg.Pool, tlv_ws: uuid.UUID, installed: pathlib.Path
) -> None:
    await install_then_delete(db_pool, installed)
    body = tr.ImportTemplateIn(
        template="vues-demo", list_view_decisions={"epics": {"backlog": "overwrite"}}
    )
    with pytest.raises(HTTPException) as exc:
        await tr.import_template(WS, body, _FakeRequest(db_pool))  # type: ignore[arg-type]
    assert exc.value.status_code == 422
    assert exc.value.detail == {
        "message": "décisions de vues refusées",
        "issues": [
            "bloc 'epics', vue 'backlog' : 'overwrite' ne s'applique pas à ask_restore"
            " (attendu : restore ou skip)"
        ],
    }


async def test_rest_reponse_inadaptee_avec_drapeau_porte_aussi_le_plan(
    db_pool: asyncpg.Pool, tlv_ws: uuid.UUID, installed: pathlib.Path
) -> None:
    await install_then_delete(db_pool, installed)
    body = tr.ImportTemplateIn(
        template="vues-demo",
        list_view_decisions={"epics": {"backlog": "overwrite"}},
        require_list_view_decisions=True,
    )
    with pytest.raises(HTTPException) as exc:
        await tr.import_template(WS, body, _FakeRequest(db_pool))  # type: ignore[arg-type]
    detail = exc.value.detail
    assert isinstance(detail, dict)
    assert detail["message"] == "décisions de vues refusées"
    assert detail["unanswered"] == []  # une réponse a été donnée, inadaptée
    assert {p["plan"] for p in detail["list_view_plan"]} == {"ask_restore", "unchanged"}


# ── MCP ─────────────────────────────────────────────────────────────────────


def test_mcp_outil_declare_le_drapeau() -> None:
    tool = next(t for t in _TOOLS if t.name == "import_template")
    prop = tool.inputSchema["properties"]["require_list_view_decisions"]
    assert prop["type"] == "boolean" and prop["default"] is False
    assert (
        prop["description"]
        == tr.ImportTemplateIn.model_fields["require_list_view_decisions"].description
    )  # un seul contrat, REST et MCP
    assert "require_list_view_decisions" in (tool.description or "")


async def test_mcp_drapeau_refuse_avec_plan_puis_defaut_sans_drapeau(
    db_pool: asyncpg.Pool, tlv_ws: uuid.UUID, installed: pathlib.Path
) -> None:
    await install_then_delete(db_pool, installed)
    args = {"workspace_slug": WS, "template_slug": "vues-demo"}
    res = await _import_template(db_pool, {**args, "require_list_view_decisions": True})
    out = json.loads(res[0].text)
    assert out["error_code"] == "invalid"
    assert out["error"].startswith("questions de vues sans réponse")
    detail = out["error_detail"]
    assert detail["unanswered"] == [{"block": "epics", "view": "backlog", "plan": "ask_restore"}]
    assert {(p["block"], p["plan"]) for p in detail["list_view_plan"]} == {
        ("epics", "ask_restore"),
        ("docs", "unchanged"),
    }
    assert detail["issues"]
    assert await views_in(db_pool, "epics") == []
    applied = json.loads((await _import_template(db_pool, args))[0].text)
    assert [p["action"] for p in applied["list_view_plan"] if p["block"] == "epics"] == ["restored"]


# ── Textes du contrat ───────────────────────────────────────────────────────


def test_textes_disent_vue_differente_quelle_que_soit_l_origine() -> None:
    """`ask_overwrite` = vue différente du template : modifiée dans le bloc OU changée
    dans le template. Les textes ne doivent pas la réduire au premier cas."""
    tool = next(t for t in _TOOLS if t.name == "import_template")
    for text in (tool.description or "", DECISIONS_JSON_SCHEMA["description"]):
        assert "modifiée dans le bloc ou changée dans le template" in text
