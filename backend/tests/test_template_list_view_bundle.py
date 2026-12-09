"""Un template et ses vues de liste, lus sur disque (ticket T5, lot 1).

Disposition au repos : `<slug>.yaml` + dossier frère `<slug>.views/<vue>.yaml`.
Aucune base, aucun réseau : la structure se valide sans workspace.
"""

from __future__ import annotations

import pathlib
import shutil

import pytest
import yaml
from pydantic import ValidationError
from structlog.testing import capture_logs

from docflow.templates.bundle import (
    TemplateViewError,
    load_bundle,
    parse_view,
    require_views,
    view_fingerprint,
)
from docflow.templates.models import Template

_BASE: dict[str, object] = {
    "version": 1,
    "template": "tpl-vues",
    "label": "T",
    "functional_types": [{"slug": "epic", "label": "Epic"}],
}


@pytest.fixture()
def library(tmp_path: pathlib.Path, views_fixtures_dir: pathlib.Path) -> pathlib.Path:
    """Copie modifiable de la bibliothèque figée `vues-demo`."""
    dest = tmp_path / "lib"
    shutil.copytree(views_fixtures_dir, dest)
    return dest


# ── Modèle ──────────────────────────────────────────────────────────────────


def test_list_views_absente_vaut_liste_vide() -> None:
    assert Template.model_validate(_BASE).list_views == []


@pytest.mark.parametrize("bad", ["../evil", "Backlog", "a/b", "", "a.b"])
def test_list_views_slug_invalide_refuse(bad: str) -> None:
    with pytest.raises(ValidationError):
        Template.model_validate({**_BASE, "list_views": [bad]})


def test_list_views_doublon_refuse() -> None:
    with pytest.raises(ValidationError, match="double"):
        Template.model_validate({**_BASE, "list_views": ["bugs", "suivi", "bugs"]})


def test_template_reste_extra_forbid() -> None:
    with pytest.raises(ValidationError):
        Template.model_validate({**_BASE, "views": {"v": "name: V"}})


# ── Chargement ──────────────────────────────────────────────────────────────


def test_charge_les_deux_vues_figees(library: pathlib.Path) -> None:
    bundle = load_bundle(library / "vues-demo.yaml")
    assert bundle.template.list_views == ["backlog", "documentation"]
    assert set(bundle.views) == {"backlog", "documentation"}
    backlog = bundle.views["backlog"]
    raw = (library / "vues-demo.views" / "backlog.yaml").read_text(encoding="utf-8")
    assert backlog.content == raw  # déposé tel quel, sans réécriture
    assert backlog.name == "Backlog"
    assert backlog.fingerprint == view_fingerprint(raw)
    assert bundle.views["documentation"].name == "Documentation"


def test_template_sans_vue_charge_comme_avant(tmp_path: pathlib.Path) -> None:
    (tmp_path / "tpl-vues.yaml").write_text(yaml.dump(_BASE))
    bundle = load_bundle(tmp_path / "tpl-vues.yaml")
    assert bundle.views == {}


def test_fichier_de_vue_manquant_refuse_en_nommant_le_fichier(library: pathlib.Path) -> None:
    (library / "vues-demo.views" / "documentation.yaml").unlink()
    with pytest.raises(TemplateViewError) as exc:
        load_bundle(library / "vues-demo.yaml")
    assert "vues-demo.views/documentation.yaml" in str(exc.value)
    assert exc.value.file == "vues-demo.views/documentation.yaml"


def test_yaml_illisible_refuse_en_nommant_le_fichier(library: pathlib.Path) -> None:
    (library / "vues-demo.views" / "backlog.yaml").write_text("name: [oups\n")
    with pytest.raises(TemplateViewError) as exc:
        load_bundle(library / "vues-demo.yaml")
    assert "vues-demo.views/backlog.yaml" in str(exc.value)


def test_structure_invalide_refusee_avec_le_chemin_fautif(library: pathlib.Path) -> None:
    (library / "vues-demo.views" / "backlog.yaml").write_text("name: Backlog\n")
    with pytest.raises(TemplateViewError) as exc:
        load_bundle(library / "vues-demo.yaml")
    assert "vues-demo.views/backlog.yaml" in str(exc.value)
    assert any("levels" in issue for issue in exc.value.issues)


def test_fichier_non_cite_ignore_avec_avertissement(library: pathlib.Path) -> None:
    (library / "vues-demo.views" / "orpheline.yaml").write_text("name: O\nlevels:\n  - in: [x]\n")
    with capture_logs() as cap:
        bundle = load_bundle(library / "vues-demo.yaml")
    assert "orpheline" not in bundle.views
    warned = [e for e in cap if e["event"] == "template_list_view_file_not_cited"]
    assert warned and warned[0]["file"] == "vues-demo.views/orpheline.yaml"


def test_slug_de_template_invalide_refuse_avant_tout_chemin(tmp_path: pathlib.Path) -> None:
    raw = {**_BASE, "template": "../evil", "list_views": ["vue"]}
    (tmp_path / "evil.yaml").write_text(yaml.dump(raw))
    with pytest.raises(TemplateViewError, match="slug de template"):
        load_bundle(tmp_path / "evil.yaml")


# ── Vue isolée (surfaces texte du lot 2) ────────────────────────────────────


def test_parse_view_refuse_un_slug_de_vue_invalide() -> None:
    with pytest.raises(TemplateViewError):
        parse_view("tpl-vues", "../x", "name: V\nlevels:\n  - in: [a]\n")


def test_empreinte_ignore_la_mise_en_forme() -> None:
    bloc = "name: V\nlevels:\n  - in: [a, b]\n"
    flux = "{levels: [{in: [a, b]}], name: V}\n"
    assert view_fingerprint(bloc) == view_fingerprint(flux)
    assert view_fingerprint(bloc) != view_fingerprint("name: W\nlevels:\n  - in: [a, b]\n")


def test_require_views_refuse_une_vue_citee_non_fournie() -> None:
    tpl = Template.model_validate({**_BASE, "list_views": ["vue"]})
    with pytest.raises(TemplateViewError, match="tpl-vues.views/vue.yaml"):
        require_views(tpl, {})
