"""Un argument que l'outil ne déclare pas fait échouer l'appel (bug `795834bf`).

Avant : il était avalé. `query_documents(functional_type_slug="epic")` rendait
tout le bloc, et l'appelant agissait sur un jeu qu'il croyait filtré.
"""

from __future__ import annotations

import json
from unittest.mock import MagicMock

import pytest
from mcp.types import CallToolResult

from docflow.mcp import arguments as mcp_arguments
from docflow.mcp import server
from docflow.mcp.server import _TOOLS, _call_tool


async def _refus(
    monkeypatch: pytest.MonkeyPatch, name: str, args: dict[str, object]
) -> dict[str, object]:
    # Une base inutilisable : l'appel doit être refusé SANS l'atteindre.
    pool = MagicMock()
    pool.acquire.side_effect = AssertionError("la requête ne doit pas s'exécuter")
    monkeypatch.setattr(server, "_pool", pool)
    result = await _call_tool(name, args)
    assert isinstance(result, CallToolResult) and result.isError
    payload: dict[str, object] = json.loads(result.content[0].text)  # type: ignore[union-attr]
    return payload


async def test_query_documents_parametre_inconnu_refuse_en_le_nommant(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    payload = await _refus(
        monkeypatch,
        "query_documents",
        {"workspace_slug": "w", "block_slug": "b", "functional_type_slug": "epic"},
    )
    assert payload["error_code"] == "invalid"
    assert "functional_type_slug" in str(payload["error"])
    # La correction est dans la réponse : le bon nom figure parmi les acceptés.
    assert "type_slugs" in str(payload["error"])
    detail = payload["error_detail"]
    assert isinstance(detail, dict)
    assert detail["unknown"] == ["functional_type_slug"]
    assert "type_slugs" in detail["accepted"]


async def test_search_documents_ne_laisse_plus_croire_a_un_perimetre(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    payload = await _refus(monkeypatch, "search_documents", {"q": "x", "workspace_slug": "w"})
    assert "workspace_slug" in str(payload["error"])


async def test_la_valeur_de_l_argument_n_est_pas_renvoyee(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    payload = await _refus(monkeypatch, "list_workspaces", {"jeton": "s3cr3t-valeur"})
    assert "s3cr3t-valeur" not in json.dumps(payload)


@pytest.mark.parametrize("tool", _TOOLS, ids=lambda t: t.name)
def test_chaque_outil_accepte_ses_parametres_declares_et_eux_seuls(tool: object) -> None:
    """Parcourt le catalogue : un outil ajouté demain est couvert sans y penser."""
    declared = dict.fromkeys(tool.inputSchema.get("properties") or {}, "x")  # type: ignore[attr-defined]
    assert mcp_arguments.unknown_argument_error(tool, declared) is None  # type: ignore[arg-type]
    refused = mcp_arguments.unknown_argument_error(tool, {**declared, "nexiste_pas": 1})  # type: ignore[arg-type]
    assert refused is not None and refused["error_detail"]["unknown"] == ["nexiste_pas"]  # type: ignore[index]


async def test_un_outil_inconnu_garde_son_code_dedie(monkeypatch: pytest.MonkeyPatch) -> None:
    payload = await _refus(monkeypatch, "nexiste_pas", {"a": 1})
    assert payload["error_code"] == "unknown_tool"
