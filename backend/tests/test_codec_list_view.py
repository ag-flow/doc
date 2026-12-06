"""Codec `list-view` — grammaire et validation de structure (épic Vues de liste, T1)."""

from __future__ import annotations

from typing import Any

from docflow.codecs import codec_for
from docflow.codecs.list_view import ListViewCodec
from docflow.codecs.list_view.validate import validate_structure

CODEC = ListViewCodec()


def test_vue_minimale_valide() -> None:
    assert validate_structure({"name": "V", "levels": [{"in": ["feature"]}]}) == []


def test_sans_niveau_est_refuse() -> None:
    assert any(e.code == "missing_levels" for e in validate_structure({"name": "V"}))
    assert any(e.code == "invalid_levels" for e in validate_structure({"name": "V", "levels": []}))


def test_nom_obligatoire() -> None:
    assert any(e.code == "missing_name" for e in validate_structure({"levels": [{}]}))


def test_display_inconnu_liste_les_valeurs() -> None:
    view: dict[str, Any] = {
        "name": "V",
        "levels": [{}],
        "filters": [{"property": "p", "type": "t", "display": "radio"}],
    }
    errs = validate_structure(view)
    assert any(e.code == "unknown_filter_display" and "tags" in e.allowed for e in errs)


def test_in_doit_etre_une_liste_de_slugs() -> None:
    assert any(
        e.code == "invalid_in"
        for e in validate_structure({"name": "V", "levels": [{"in": "feature"}]})
    )


def test_filtre_valide_passe() -> None:
    view: dict[str, Any] = {
        "name": "V",
        "levels": [{"in": ["feature"]}],
        "columns": {"feature": ["statut"]},
        "filters": [{"property": "statut", "type": "feature", "display": "tags"}],
    }
    assert validate_structure(view) == []


def test_le_codec_est_servi_par_le_registre() -> None:
    assert isinstance(codec_for("list-view"), ListViewCodec)


def test_yaml_casse_donne_content_unparseable() -> None:
    assert CODEC.validate("name: v\n  bad: [")[0].code == "content_unparseable"


def test_to_plain_text_rend_le_nom() -> None:
    assert (
        CODEC.to_plain_text("name: Backlog par statut\nlevels:\n  - {}\n") == "Backlog par statut"
    )
