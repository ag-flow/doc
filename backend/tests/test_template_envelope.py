"""Enveloppe texte `views: {<vue>: <yaml>}` à côté de `yaml_content` (T5, lot 2).

`POST /templates` et `PUT /templates/{slug}/yaml` : enveloppe optionnelle, tout
validé AVANT la première écriture. Sur PUT, absente = les fichiers de vues restent
tels quels ; présente = le dossier de vues devient exactement ce qui est fourni.
Lecture : `GET /templates/{slug}/yaml` reste du texte brut ; les vues se lisent
par `GET /templates/{slug}/source` et par l'outil MCP `get_template_yaml`.
"""

from __future__ import annotations

import json
import pathlib
import shutil

import pytest
import yaml
from fastapi import HTTPException

import docflow.templates.router as tr
from docflow.mcp.server import _TOOLS, _get_template_yaml
from docflow.templates import catalog, files_router
from docflow.templates.library_schemas import TemplateUploadIn, TemplateYamlBody

_BACKLOG = "name: Backlog bis\nlevels:\n  - in: [epic]\n"


@pytest.fixture()
def lib(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch, views_fixtures_dir: pathlib.Path
) -> pathlib.Path:
    dest = tmp_path / "lib"
    shutil.copytree(views_fixtures_dir, dest)
    monkeypatch.setattr(tr, "_TEMPLATES_DIR", dest)
    monkeypatch.setattr(catalog, "TEMPLATES_DIR", dest)
    return dest


def _source(lib: pathlib.Path, *, slug: str = "vues-demo", **changes: object) -> str:
    raw = yaml.safe_load((lib / "vues-demo.yaml").read_text(encoding="utf-8"))
    raw.update(template=slug, **changes)
    return yaml.safe_dump(raw, allow_unicode=True, sort_keys=False)


def _views(lib: pathlib.Path) -> dict[str, str]:
    folder = lib / "vues-demo.views"
    return {p.stem: p.read_text(encoding="utf-8") for p in sorted(folder.glob("*.yaml"))}


def _snapshot(lib: pathlib.Path) -> dict[str, str]:
    return {str(p.relative_to(lib)): p.read_text() for p in sorted(lib.rglob("*")) if p.is_file()}


async def _refused(coro: object, status: int = 422) -> HTTPException:
    with pytest.raises(HTTPException) as exc:
        await coro  # type: ignore[misc]
    assert exc.value.status_code == status
    return exc.value


# ── POST /templates ─────────────────────────────────────────────────────────


async def test_post_avec_vues_installe_le_template_et_son_dossier(lib: pathlib.Path) -> None:
    body = TemplateUploadIn(yaml_content=_source(lib, slug="vues-copie"), views=_views(lib))
    info = await tr.create_template_from_upload(body)
    assert info.list_views == ["backlog", "documentation"]
    assert _views(lib) == {
        p.stem: p.read_text(encoding="utf-8") for p in (lib / "vues-copie.views").glob("*.yaml")
    }
    assert set(catalog.find_bundle("vues-copie").views) == {"backlog", "documentation"}


async def test_post_sans_enveloppe_template_sans_vue_inchange(lib: pathlib.Path) -> None:
    body = TemplateUploadIn(yaml_content=_source(lib, slug="sans-vue", list_views=[]))
    info = await tr.create_template_from_upload(body)
    assert info.list_views == [] and (lib / "sans-vue.yaml").is_file()
    assert not (lib / "sans-vue.views").exists()


async def test_post_vue_citee_manquante_refusee_en_nommant_le_fichier(lib: pathlib.Path) -> None:
    before = _snapshot(lib)
    views = {"backlog": _views(lib)["backlog"]}
    err = await _refused(
        tr.create_template_from_upload(
            TemplateUploadIn(yaml_content=_source(lib, slug="vues-copie"), views=views)
        )
    )
    assert err.detail["file"] == "vues-copie.views/documentation.yaml"  # type: ignore[index]
    assert _snapshot(lib) == before


async def test_post_template_qui_cite_des_vues_sans_enveloppe_refuse(lib: pathlib.Path) -> None:
    err = await _refused(
        tr.create_template_from_upload(TemplateUploadIn(yaml_content=_source(lib, slug="cp")))
    )
    assert err.detail["file"] == "cp.views/backlog.yaml"  # type: ignore[index]
    assert not (lib / "cp.yaml").exists()


async def test_post_vue_non_citee_refusee(lib: pathlib.Path) -> None:
    views = {**_views(lib), "orpheline": _BACKLOG}
    err = await _refused(
        tr.create_template_from_upload(
            TemplateUploadIn(yaml_content=_source(lib, slug="vues-copie"), views=views)
        )
    )
    assert "orpheline" in str(err.detail)
    assert not (lib / "vues-copie.yaml").exists()


async def test_post_cle_de_vue_hors_regle_refusee_avant_tout_chemin(lib: pathlib.Path) -> None:
    before = _snapshot(lib)
    views = {**_views(lib), "../evasion": _BACKLOG}
    await _refused(
        tr.create_template_from_upload(
            TemplateUploadIn(yaml_content=_source(lib, slug="vues-copie"), views=views)
        )
    )
    assert _snapshot(lib) == before
    assert not (lib.parent / "evasion.yaml").exists()


async def test_post_vue_structurellement_invalide_refusee(lib: pathlib.Path) -> None:
    views = {**_views(lib), "backlog": "name: B\n"}  # `levels` manquant
    err = await _refused(
        tr.create_template_from_upload(
            TemplateUploadIn(yaml_content=_source(lib, slug="vues-copie"), views=views)
        )
    )
    assert err.detail["file"] == "vues-copie.views/backlog.yaml"  # type: ignore[index]
    assert err.detail["issues"]  # type: ignore[index]
    assert not (lib / "vues-copie.yaml").exists()


async def test_post_slug_deja_installe_409(lib: pathlib.Path) -> None:
    await _refused(
        tr.create_template_from_upload(
            TemplateUploadIn(yaml_content=_source(lib), views=_views(lib))
        ),
        status=409,
    )


# ── PUT /templates/{slug}/yaml ──────────────────────────────────────────────


async def test_put_sans_enveloppe_garde_les_fichiers_de_vues(lib: pathlib.Path) -> None:
    (lib / "vues-demo.views" / "brouillon.yaml").write_text(_BACKLOG)  # non cité : intouché
    views_before = _views(lib)
    info = await tr.update_template_yaml(
        "vues-demo", TemplateYamlBody(yaml_content=_source(lib, version=9))
    )
    assert info.version == 9 and info.list_views == ["backlog", "documentation"]
    assert _views(lib) == views_before
    assert yaml.safe_load((lib / "vues-demo.yaml").read_text())["version"] == 9


async def test_put_sans_enveloppe_vue_nouvellement_citee_absente_refusee(
    lib: pathlib.Path,
) -> None:
    before = _snapshot(lib)
    body = TemplateYamlBody(
        yaml_content=_source(lib, version=9, list_views=["backlog", "documentation", "bugs"])
    )
    err = await _refused(tr.update_template_yaml("vues-demo", body))
    assert err.detail["file"] == "vues-demo.views/bugs.yaml"  # type: ignore[index]
    assert _snapshot(lib) == before


async def test_put_avec_enveloppe_le_dossier_devient_exactement_les_vues(
    lib: pathlib.Path,
) -> None:
    body = TemplateYamlBody(
        yaml_content=_source(lib, version=9, list_views=["backlog", "bugs"]),
        views={"backlog": _BACKLOG, "bugs": "name: Bugs\nlevels:\n  - in: [bug]\n"},
    )
    info = await tr.update_template_yaml("vues-demo", body)
    assert info.list_views == ["backlog", "bugs"]
    assert set(_views(lib)) == {"backlog", "bugs"}
    assert _views(lib)["backlog"] == _BACKLOG


async def test_put_enveloppe_vide_retire_le_dossier(lib: pathlib.Path) -> None:
    body = TemplateYamlBody(yaml_content=_source(lib, version=9, list_views=[]), views={})
    await tr.update_template_yaml("vues-demo", body)
    assert not (lib / "vues-demo.views").exists()


async def test_put_vue_invalide_ne_touche_a_rien(lib: pathlib.Path) -> None:
    before = _snapshot(lib)
    body = TemplateYamlBody(
        yaml_content=_source(lib, version=9),
        views={**_views(lib), "documentation": "levels: pas une liste\n"},
    )
    err = await _refused(tr.update_template_yaml("vues-demo", body))
    assert err.detail["file"] == "vues-demo.views/documentation.yaml"  # type: ignore[index]
    assert _snapshot(lib) == before


async def test_put_template_inconnu_404(lib: pathlib.Path) -> None:
    body = TemplateYamlBody(yaml_content=_source(lib, slug="inconnu"))
    await _refused(tr.update_template_yaml("inconnu", body), status=404)


# ── Lecture ─────────────────────────────────────────────────────────────────


async def test_get_yaml_reste_du_texte_brut(lib: pathlib.Path) -> None:
    text = await tr.get_template_yaml("vues-demo")
    assert text == (lib / "vues-demo.yaml").read_text()


async def test_source_rend_le_yaml_et_les_vues(lib: pathlib.Path) -> None:
    (lib / "vues-demo.views" / "brouillon.yaml").write_text(_BACKLOG)  # non cité : pas rendu
    out = await files_router.get_template_source("vues-demo")
    assert out.template == "vues-demo"
    assert out.yaml_content == (lib / "vues-demo.yaml").read_text()
    cited = {k: v for k, v in _views(lib).items() if k != "brouillon"}
    assert out.views == cited and set(cited) == {"backlog", "documentation"}


async def test_source_template_inconnu_404(lib: pathlib.Path) -> None:
    await _refused(files_router.get_template_source("inconnu"), status=404)


async def test_mcp_get_template_yaml_rend_les_vues(lib: pathlib.Path) -> None:
    out = json.loads((await _get_template_yaml("vues-demo"))[0].text)
    assert set(out) == {"template", "yaml_content", "views"}
    assert out["yaml_content"] == (lib / "vues-demo.yaml").read_text()
    assert set(out["views"]) == {"backlog", "documentation"}
    tool = next(t for t in _TOOLS if t.name == "get_template_yaml")
    assert "views" in (tool.description or "")


# ── Template dont le slug ne peut pas nommer un chemin ──────────────────────


def _unpathable(lib: pathlib.Path) -> str:
    """Template posé à la main dans la bibliothèque, qui cite des vues mais dont le
    slug ne passe pas la règle de chemin : son dossier de vues ne peut se nommer."""
    slug = "Vues.Demo"
    (lib / "vues-hors-regle.yaml").write_text(_source(lib, slug=slug), encoding="utf-8")
    return slug


async def test_mcp_get_template_yaml_slug_hors_regle_erreur_structuree(lib: pathlib.Path) -> None:
    out = json.loads((await _get_template_yaml(_unpathable(lib)))[0].text)
    assert out["error_code"] == "invalid"
    assert "Vues.Demo" in out["error"]


async def test_rest_slug_hors_regle_refus_propre_jamais_500(lib: pathlib.Path) -> None:
    slug = _unpathable(lib)
    for route in (
        files_router.get_template_source(slug),
        files_router.download_template(slug),
        tr.export_template(slug),
    ):
        err = await _refused(route)
        assert "Vues.Demo" in str(err.detail)
