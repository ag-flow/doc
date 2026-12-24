"""Tests de la substitution JSON-safe des variables d'automates."""

from __future__ import annotations

import json

import pytest

from docflow.automations.substitution import (
    render_and_validate,
    render_body,
    unresolved_variables,
)


def test_simple_substitution() -> None:
    tpl = '{"path": "{id_document}", "title": "{title}"}'
    result = render_body(tpl, {"id_document": "abc-123", "title": "Hello"})
    assert result == '{"path": "abc-123", "title": "Hello"}'


def test_content_with_quotes_produces_valid_json() -> None:
    """Un contenu avec guillemets ne doit pas casser le JSON."""
    tpl = '{"path": "{id_document}", "content": "{content}", "title": "{title}"}'
    variables = {
        "id_document": "uuid-1",
        "content": 'Line 1\nLine with "quotes" inside',
        "title": "My doc",
    }
    rendered = render_and_validate(tpl, variables)
    assert rendered is not None, "Le rendu doit être du JSON valide"
    parsed = json.loads(rendered)
    assert parsed["content"] == 'Line 1\nLine with "quotes" inside'
    assert parsed["path"] == "uuid-1"


def test_content_with_backslash_produces_valid_json() -> None:
    tpl = '{"content": "{content}"}'
    variables = {"content": "path\\to\\file"}
    rendered = render_and_validate(tpl, variables)
    assert rendered is not None
    assert json.loads(rendered)["content"] == "path\\to\\file"


def test_content_with_newline_produces_valid_json() -> None:
    tpl = '{"content": "{content}"}'
    variables = {"content": "line1\nline2\nline3"}
    rendered = render_and_validate(tpl, variables)
    assert rendered is not None
    assert json.loads(rendered)["content"] == "line1\nline2\nline3"


def test_invalid_template_returns_none() -> None:
    """Un template mal formé (variable hors chaîne JSON) retourne None."""
    tpl = '{"value": {id_document}}'  # variable sans guillemets = JSON invalide
    result = render_and_validate(tpl, {"id_document": "abc"})
    # "abc" n'est pas un token JSON valide à cette position
    assert result is None


def test_empty_variables() -> None:
    tpl = '{"key": "value"}'
    rendered = render_and_validate(tpl, {})
    assert rendered is not None
    assert json.loads(rendered) == {"key": "value"}


def test_unicode_content() -> None:
    tpl = '{"content": "{content}"}'
    variables = {"content": "Héllo wörld 🦋"}
    rendered = render_and_validate(tpl, variables)
    assert rendered is not None
    assert json.loads(rendered)["content"] == "Héllo wörld 🦋"


@pytest.mark.parametrize(
    "content",
    [
        'say "hello"',
        "tab\there",
        "cr\rhere",
        "null\x00byte",
        "back\\slash",
        'mix\n"of"\nthings',
    ],
)
def test_various_special_chars(content: str) -> None:
    tpl = '{"content": "{content}"}'
    rendered = render_and_validate(tpl, {"content": content})
    assert rendered is not None, f"Doit être valide pour : {content!r}"
    assert json.loads(rendered)["content"] == content


# ── Détection des variables non résolues (fail-loud, cf. bug indexation) ──────


def test_unresolved_variables_detecte_placeholder_manquant() -> None:
    tpl = '{"bloc": "{event.blockSlug}", "type": "{event.functionalTypeSlug}"}'
    missing = unresolved_variables(tpl, {"event.code": "updated.v1"})
    assert missing == ["event.blockSlug", "event.functionalTypeSlug"]


def test_unresolved_variables_vide_quand_tout_est_fourni() -> None:
    tpl = '{"bloc": "{event.blockSlug}", "doc": "{id_document}"}'
    assert unresolved_variables(tpl, {"event.blockSlug": "epics", "id_document": "x"}) == []


def test_unresolved_variables_ignore_les_accolades_json_de_structure() -> None:
    """Les accolades de structure JSON ne sont pas des placeholders."""
    tpl = '{"payload": {"nested": "{id_document}"}, "empty": {}}'
    assert unresolved_variables(tpl, {"id_document": "x"}) == []


def test_unresolved_variables_ne_scanne_pas_les_valeurs_substituees() -> None:
    """Un contenu qui contient des accolades ne doit pas être pris pour un
    placeholder : la détection porte sur le GABARIT, pas sur le rendu."""
    tpl = '{"content": "{content}"}'
    variables = {"content": "exemple de gabarit littéral : {event.blockSlug}"}
    # `content` est fourni → aucun placeholder non résolu dans le gabarit.
    assert unresolved_variables(tpl, variables) == []
    rendered = render_and_validate(tpl, variables)
    assert rendered is not None
    assert json.loads(rendered)["content"] == "exemple de gabarit littéral : {event.blockSlug}"


# ── Une valeur insérée n'est jamais réinterprétée (bug f4272306) ──────────────
#
# Le remplacement clé par clé relisait le texte déjà produit : un document qui
# citait `{event.blockSlug}` partait avec « documentation » à la place, selon
# l'ordre des variables. Seuls les emplacements du GABARIT se remplacent.

_CITED = "{id_document} {title} {content} {doc_type} {doc_url} {event.code} {event.blockSlug}"


def _all_variables(content: str = _CITED, title: str = "Titre") -> dict[str, str]:
    return {
        "id_document": "doc-1",
        "title": title,
        "content": content,
        "doc_type": "md",
        "doc_url": "https://doc.example/ws/w/blocs/b/documents/doc-1",
        "event.code": "docflow.document.updated.v1",
        "event.blockSlug": "documentation",
    }


_TPL = (
    '{"id": "{id_document}", "title": "{title}", "content": "{content}", '
    '"type": "{doc_type}", "url": "{doc_url}", "code": "{event.code}", '
    '"bloc": "{event.blockSlug}"}'
)


def test_un_contenu_qui_cite_chaque_variable_part_intact() -> None:
    rendered = render_and_validate(_TPL, _all_variables())
    assert rendered is not None
    assert json.loads(rendered)["content"] == _CITED


def test_un_titre_qui_cite_une_variable_part_intact() -> None:
    rendered = render_and_validate(_TPL, _all_variables(title="Voir {event.blockSlug}"))
    assert rendered is not None
    assert json.loads(rendered)["title"] == "Voir {event.blockSlug}"


def test_le_rendu_ne_depend_pas_de_l_ordre_des_variables() -> None:
    variables = _all_variables()
    reversed_order = dict(reversed(list(variables.items())))
    assert render_body(_TPL, variables) == render_body(_TPL, reversed_order)


def test_une_variable_repetee_dans_le_gabarit_est_remplacee_partout() -> None:
    tpl = '{"a": "{event.blockSlug}", "b": "{event.blockSlug}/{event.blockSlug}"}'
    rendered = render_and_validate(tpl, {"event.blockSlug": "epics"})
    assert rendered is not None
    assert json.loads(rendered) == {"a": "epics", "b": "epics/epics"}


@pytest.mark.parametrize(
    "content",
    ["", '{"path": "{event.workspaceSlug}/documentation/{id_document}"}', "a\\{title}\nb"],
)
def test_un_contenu_json_ou_vide_reste_valide_et_intact(content: str) -> None:
    rendered = render_and_validate(_TPL, _all_variables(content=content))
    assert rendered is not None
    assert json.loads(rendered)["content"] == content


def test_une_variable_inconnue_citee_dans_le_contenu_ne_bloque_pas() -> None:
    variables = _all_variables(content="exemple : {event.inconnue}")
    assert unresolved_variables(_TPL, variables) == []
    rendered = render_and_validate(_TPL, variables)
    assert rendered is not None
    assert json.loads(rendered)["content"] == "exemple : {event.inconnue}"


def test_rejouer_le_meme_rendu_donne_le_meme_corps() -> None:
    assert render_body(_TPL, _all_variables()) == render_body(_TPL, _all_variables())


def test_l_url_de_pre_condition_ne_reinterprete_pas_une_valeur() -> None:
    from docflow.automations.precheck import render_target

    url, _ = render_target(
        {"url": "https://rag.example/{event.blockSlug}/{title}"},
        {"title": "{event.blockSlug}", "event.blockSlug": "epics"},
    )
    assert url == "https://rag.example/epics/%7Bevent.blockSlug%7D"
