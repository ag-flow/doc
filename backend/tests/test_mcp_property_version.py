"""La version d'une valeur de propriété se LIT (bug `77a21e59`).

`set_property_value` exige la version courante de la valeur ; aucun outil ne la
rendait, il fallait provoquer le conflit pour l'apprendre.
"""

from __future__ import annotations

import json
import uuid
from typing import Any

import asyncpg
import pytest_asyncio
from mcp.types import TextContent

from docflow.documents import service as doc_svc
from docflow.mcp.server import _get_property_value, _list_property_values, _set_property_value
from docflow.properties import service as prop_svc
from docflow.schemas.document import DocumentCreate
from docflow.schemas.properties import PropertiesDefCreate
from docflow.schemas.types import FunctionalTypeCreate
from docflow.types import service as type_svc

_WS = "test-ws"


def _json(result: list[TextContent]) -> Any:
    return json.loads(result[0].text)


@pytest_asyncio.fixture
async def doc_id(db_pool: asyncpg.Pool, test_workspace: dict[str, object]) -> str:
    await type_svc.create_type(db_pool, _WS, FunctionalTypeCreate(slug="note", label="Note"))
    await prop_svc.create_def(
        db_pool, _WS, "note", PropertiesDefCreate(slug="auteur", label="Auteur", type="text")
    )
    wk: uuid.UUID = await db_pool.fetchval(
        "SELECT workspace_technical_key FROM workspace WHERE slug = $1", _WS
    )
    block_id: uuid.UUID = await db_pool.fetchval(
        "INSERT INTO data_block (slug, label, functional_type_ref, workspace_technical_key) "
        "SELECT 'notes', 'Notes', id, $1 FROM functional_type "
        "WHERE workspace_technical_key = $1 AND slug = 'note' RETURNING id",
        wk,
    )
    doc = await doc_svc.create_document(
        db_pool,
        _WS,
        DocumentCreate(title="N1", block_id=block_id, functional_type_slug="note"),
    )
    return str(doc.doc_technical_key)


async def _lue(pool: asyncpg.Pool, doc_id: str) -> int:
    """Version rendue par la liste, vérifiée identique à la lecture unitaire."""
    entry = next(
        p
        for p in _json(await _list_property_values(pool, _WS, doc_id))
        if p["prop_slug"] == "auteur"
    )
    single = _json(await _get_property_value(pool, _WS, doc_id, "auteur"))
    assert single["version"] == entry["version"]
    return int(entry["version"])


async def _ecrit(pool: asyncpg.Pool, doc_id: str, value: str, version: int) -> Any:
    return _json(
        await _set_property_value(
            pool,
            {
                "workspace_slug": _WS,
                "doc_id": doc_id,
                "prop_slug": "auteur",
                "value": value,
                "expected_version": version,
            },
        )
    )


async def test_lire_puis_ecrire_reussit_sans_erreur_prealable(
    db_pool: asyncpg.Pool, doc_id: str
) -> None:
    # Valeur jamais posée : la version lue est 0, celle qu'attend l'écriture.
    assert await _lue(db_pool, doc_id) == 0
    for value, expected in [("a", 0), ("b", 1), ("c", 2)]:
        version = await _lue(db_pool, doc_id)
        assert version == expected
        assert (await _ecrit(db_pool, doc_id, value, version))["updated"] is True


async def test_version_perimee_le_refus_nomme_expected_version(
    db_pool: asyncpg.Pool, doc_id: str
) -> None:
    await _ecrit(db_pool, doc_id, "a", 0)
    refus = await _ecrit(db_pool, doc_id, "b", 0)
    assert "expected_version" in refus["error"]
    # Contrat inchangé pour les clients existants : même code, même détail.
    assert refus["error_code"] == "conflict"
    assert refus["error_detail"] == {"version": 1, "value": "a", "allowed_value_slug": None}
