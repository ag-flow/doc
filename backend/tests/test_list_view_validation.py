"""Validation des renvois d'une vue de liste au workspace (épic Vues de liste, T2)."""

from __future__ import annotations

import uuid

import asyncpg
import pytest
from fastapi import HTTPException

from docflow.documents.list_view_validation import ensure_list_view_valid

_WS = "test-ws"


async def _add_props(pool: asyncpg.Pool, type_id: uuid.UUID) -> None:
    """Ajoute à `root-type` : `etat` (restricted_list, 1 valeur), `prio` (text),
    `vide` (restricted_list sans valeur)."""
    etat = await pool.fetchval(
        "INSERT INTO properties_defs (slug, label, functional_type_ref, type) "
        "VALUES ('etat', 'État', $1, 'restricted_list') RETURNING id",
        type_id,
    )
    await pool.execute(
        "INSERT INTO properties_allowed_values (property_def_ref, slug, label) "
        "VALUES ($1, 'ouvert', 'Ouvert')",
        etat,
    )
    await pool.execute(
        "INSERT INTO properties_defs (slug, label, functional_type_ref, type) "
        "VALUES ('prio', 'Priorité', $1, 'text')",
        type_id,
    )
    await pool.execute(
        "INSERT INTO properties_defs (slug, label, functional_type_ref, type) "
        "VALUES ('vide', 'Vide', $1, 'restricted_list')",
        type_id,
    )


async def _raises_code(pool: asyncpg.Pool, yaml: str, code: str) -> None:
    with pytest.raises(HTTPException) as exc:
        async with pool.acquire() as conn:
            await ensure_list_view_valid(conn, _WS, yaml)
    assert exc.value.status_code == 422
    issues = exc.value.detail["issues"]  # type: ignore[index]
    assert any(i["code"] == code for i in issues), issues


async def test_vue_valide_passe(db_pool: asyncpg.Pool, test_block: dict[str, object]) -> None:
    await _add_props(db_pool, test_block["type_id"])  # type: ignore[arg-type]
    yaml = (
        "name: V\nlevels:\n  - in: [root-type]\n"
        "columns:\n  root-type: [prio]\n"
        "filters:\n  - property: etat\n    type: root-type\n    display: tags\n"
    )
    async with db_pool.acquire() as conn:
        await ensure_list_view_valid(conn, _WS, yaml)  # ne lève pas


async def test_in_type_inconnu_refuse(db_pool: asyncpg.Pool, test_block: dict[str, object]) -> None:
    await _add_props(db_pool, test_block["type_id"])  # type: ignore[arg-type]
    await _raises_code(db_pool, "name: V\nlevels:\n  - in: [nexistepas]\n", "unknown_type")


async def test_colonne_propriete_absente_refuse(
    db_pool: asyncpg.Pool, test_block: dict[str, object]
) -> None:
    await _add_props(db_pool, test_block["type_id"])  # type: ignore[arg-type]
    yaml = "name: V\nlevels:\n  - in: [root-type]\ncolumns:\n  root-type: [absente]\n"
    await _raises_code(db_pool, yaml, "unknown_property")


async def test_filtre_tags_sur_propriete_non_restricted_refuse(
    db_pool: asyncpg.Pool, test_block: dict[str, object]
) -> None:
    await _add_props(db_pool, test_block["type_id"])  # type: ignore[arg-type]
    yaml = (
        "name: V\nlevels:\n  - in: [root-type]\n"
        "filters:\n  - property: prio\n    type: root-type\n    display: tags\n"
    )
    await _raises_code(db_pool, yaml, "property_not_restricted")


async def test_filtre_tags_sur_restricted_sans_valeur_refuse(
    db_pool: asyncpg.Pool, test_block: dict[str, object]
) -> None:
    await _add_props(db_pool, test_block["type_id"])  # type: ignore[arg-type]
    yaml = (
        "name: V\nlevels:\n  - in: [root-type]\n"
        "filters:\n  - property: vide\n    type: root-type\n    display: tags\n"
    )
    await _raises_code(db_pool, yaml, "property_not_restricted")


async def test_structure_invalide_refuse(
    db_pool: asyncpg.Pool, test_block: dict[str, object]
) -> None:
    await _raises_code(db_pool, "name: V\n", "missing_levels")


async def test_update_document_valide_une_vue(
    db_pool: asyncpg.Pool, test_block: dict[str, object]
) -> None:
    """Éditer une vue par la voie générique `update_document` la revalide (T6)."""
    from docflow.documents import service as doc_svc
    from docflow.list_views.service import ListViewCreate, create_block_view
    from docflow.schemas.document import DocumentUpdate

    await _add_props(db_pool, test_block["type_id"])  # type: ignore[arg-type]
    view = await create_block_view(
        db_pool,
        _WS,
        str(test_block["slug"]),
        ListViewCreate(title="V", content="name: V\nlevels:\n  - in: [root-type]\n"),
        None,
    )
    # Un update citant un type inconnu est refusé (422), comme à la création.
    with pytest.raises(HTTPException) as exc:
        await doc_svc.update_document(
            db_pool,
            _WS,
            view.id,
            DocumentUpdate(content="name: V\nlevels:\n  - in: [nexistepas]\n", expected_version=1),
        )
    assert exc.value.status_code == 422
    # Un update valide passe.
    await doc_svc.update_document(
        db_pool,
        _WS,
        view.id,
        DocumentUpdate(content="name: V2\nlevels:\n  - in: [root-type]\n", expected_version=1),
    )
