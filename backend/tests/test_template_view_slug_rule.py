"""Règle des slugs de vues de liste (ticket T5, lot 2, correctif préalable).

Un slug de `list_views` devient le slug d'un document RACINE : il suit la règle
des slugs de documents (2–80 car., minuscules, chiffres, tirets, alphanumérique
aux deux bouts), bornée à 76 caractères pour que le slug suffixé d'une collision
(`<slug>-<n>`, cf. `next_free_child_suffix`) la respecte encore. Une vue créée à
la main (T1) suit la règle des documents telle quelle : entrée utilisateur
validée avant tout usage comme identifiant.
"""

from __future__ import annotations

import json
import pathlib
import uuid

import asyncpg
import pytest
from pydantic import ValidationError

from docflow.documents.slug import (
    DOCUMENT_SLUG_RE,
    SUFFIXABLE_BASE_MAX,
    validate_document_slug,
)
from docflow.list_views.service import ListViewCreate
from docflow.mcp.server import _create_list_view
from docflow.schemas.document import DocumentCreateInBlock
from docflow.templates.bundle import TemplateViewError, parse_view
from docflow.templates.library_write import write_template_files
from docflow.templates.models import Template, validate_view_slug

_BASE: dict[str, object] = {
    "version": 1,
    "template": "tpl-vues",
    "label": "T",
    "functional_types": [{"slug": "epic", "label": "Epic"}],
}
_VIEW = "name: V\nlevels:\n  - in: [epic]\n"

# Refusés par la règle des documents : soulignement, tiret final ou initial,
# un seul caractère, majuscule, séparateur de chemin.
_NOT_DOCUMENT_SLUGS = ["a_b", "backlog-", "-backlog", "b", "Backlog", "a/b", "..", ""]


# ── Règle unique ────────────────────────────────────────────────────────────


def test_la_regle_des_documents_est_definie_une_fois() -> None:
    # Le schéma des documents s'appuie sur la règle partagée, sans copie locale.
    import docflow.schemas.document as schema

    assert not hasattr(schema, "_SLUG_RE")
    with pytest.raises(ValidationError):
        DocumentCreateInBlock(title="t", slug="a_b")
    assert DocumentCreateInBlock(title="t", slug="ok-1").slug == "ok-1"


@pytest.mark.parametrize("bad", _NOT_DOCUMENT_SLUGS)
def test_validate_document_slug_refuse(bad: str) -> None:
    with pytest.raises(ValueError, match="slug invalide"):
        validate_document_slug(bad)


def test_validate_document_slug_borne_la_longueur() -> None:
    assert validate_document_slug("a" * 80) == "a" * 80
    with pytest.raises(ValueError):
        validate_document_slug("a" * 81)
    with pytest.raises(ValueError, match="2–10"):
        validate_document_slug("a" * 11, max_length=10)


# ── list_views du template ──────────────────────────────────────────────────


@pytest.mark.parametrize("bad", _NOT_DOCUMENT_SLUGS)
def test_list_views_suit_la_regle_des_documents(bad: str) -> None:
    with pytest.raises(ValidationError, match="list_views"):
        Template.model_validate({**_BASE, "list_views": [bad]})


def test_list_views_garde_la_place_du_suffixe() -> None:
    longest = "v" * SUFFIXABLE_BASE_MAX
    assert Template.model_validate({**_BASE, "list_views": [longest]}).list_views == [longest]
    with pytest.raises(ValidationError):
        Template.model_validate({**_BASE, "list_views": [longest + "w"]})
    # Le slug suffixé d'une collision reste un slug de document valide.
    assert DOCUMENT_SLUG_RE.match(f"{longest}-999")
    assert len(f"{longest}-999") <= 80


def test_parse_view_applique_la_meme_regle() -> None:
    with pytest.raises(TemplateViewError, match="slug de vue"):
        parse_view("tpl-vues", "a_b", _VIEW)
    assert parse_view("tpl-vues", "a-b", _VIEW).slug == "a-b"


def test_ecriture_de_bibliotheque_refuse_un_slug_de_vue_hors_regle(
    tmp_path: pathlib.Path,
) -> None:
    with pytest.raises(ValueError, match="slug de vue"):
        write_template_files(tmp_path, "tpl-vues", "x: 1\n", {"a_b": _VIEW})
    assert list(tmp_path.iterdir()) == []


def test_validate_view_slug_borne_a_la_base_suffixable() -> None:
    assert validate_view_slug("v" * SUFFIXABLE_BASE_MAX)
    with pytest.raises(ValueError):
        validate_view_slug("v" * (SUFFIXABLE_BASE_MAX + 1))


# ── Vue créée à la main (T1) ────────────────────────────────────────────────


@pytest.mark.parametrize("bad", [*_NOT_DOCUMENT_SLUGS, "a" * 81])
def test_creation_de_vue_refuse_un_slug_hors_regle(bad: str) -> None:
    with pytest.raises(ValidationError):
        ListViewCreate(title="V", slug=bad, content=_VIEW)


def test_creation_de_vue_sans_slug_ou_slug_valide() -> None:
    # Le front crée ses vues sans slug : ce chemin reste ouvert.
    assert ListViewCreate(title="V", content=_VIEW).slug is None
    assert ListViewCreate(title="V", slug="mes-bugs", content=_VIEW).slug == "mes-bugs"


async def test_mcp_creation_de_vue_slug_hors_regle_invalid(
    db_pool: asyncpg.Pool, tlv_ws: uuid.UUID
) -> None:
    res = await _create_list_view(
        db_pool,
        {"workspace_slug": "tlv-ws", "block_slug": "x", "title": "V", "slug": "a_b"},
    )
    out = json.loads(res[0].text)
    assert out["error_code"] == "invalid"
    assert not await db_pool.fetchval(
        "SELECT count(*) FROM document WHERE workspace_technical_key = $1", tlv_ws
    )
