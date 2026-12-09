"""Catalogue, galerie et MCP lisent un template AVEC ses vues (ticket T5, lot 1).

La galerie est simulée par un dictionnaire d'URL : aucun test ne sort sur le
réseau. Ce qu'on vérifie du `pull` : les vues citées sont tirées et validées
AVANT toute écriture, et un échec n'écrit rien.
"""

from __future__ import annotations

import json
import pathlib
import shutil

import httpx
import pytest
import yaml

import docflow.mcp.server as mcp_server
from docflow.templates import catalog, gallery
from docflow.templates.bundle import TemplateViewError

_BASE = "https://galerie.example/templates"


@pytest.fixture()
def library(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch, views_fixtures_dir: pathlib.Path
) -> pathlib.Path:
    dest = tmp_path / "lib"
    shutil.copytree(views_fixtures_dir, dest)
    monkeypatch.setattr(catalog, "TEMPLATES_DIR", dest)
    return dest


def _remote(views_fixtures_dir: pathlib.Path) -> dict[str, str]:
    """Galerie publiée : le template `vues-demo` et ses deux vues."""
    src = views_fixtures_dir
    return {
        f"{_BASE}/vues-demo.yaml": (src / "vues-demo.yaml").read_text(encoding="utf-8"),
        f"{_BASE}/vues-demo.views/backlog.yaml": (src / "vues-demo.views/backlog.yaml").read_text(
            encoding="utf-8"
        ),
        f"{_BASE}/vues-demo.views/documentation.yaml": (
            src / "vues-demo.views/documentation.yaml"
        ).read_text(encoding="utf-8"),
    }


@pytest.fixture()
def remote(monkeypatch: pytest.MonkeyPatch, views_fixtures_dir: pathlib.Path) -> dict[str, str]:
    """URL → contenu servi ; le test le modifie pour simuler une galerie abîmée."""
    served = _remote(views_fixtures_dir)

    async def _fake_fetch(client: httpx.AsyncClient, url: str) -> str:
        if url not in served:
            raise gallery.GalleryError(f"HTTP 404 sur {url}")
        return served[url]

    monkeypatch.setattr(gallery, "_fetch", _fake_fetch)
    return served


def _texts(res: list) -> object:  # type: ignore[type-arg]
    return json.loads(res[0].text)


# ── Catalogue ───────────────────────────────────────────────────────────────


def test_catalogue_rend_le_template_et_ses_vues(library: pathlib.Path) -> None:
    bundle = catalog.find_bundle("vues-demo")
    assert set(bundle.views) == {"backlog", "documentation"}


def test_catalogue_refuse_une_vue_manquante_sans_dire_introuvable(library: pathlib.Path) -> None:
    (library / "vues-demo.views" / "backlog.yaml").unlink()
    with pytest.raises(TemplateViewError, match="vues-demo.views/backlog.yaml"):
        catalog.find_bundle("vues-demo")


def test_catalogue_template_inconnu(library: pathlib.Path) -> None:
    with pytest.raises(ValueError, match="introuvable") as exc:
        catalog.find_bundle("inconnu")
    assert not isinstance(exc.value, TemplateViewError)


async def test_mcp_lit_les_templates_par_le_catalogue(library: pathlib.Path) -> None:
    # Plus de constante de répertoire propre au MCP : il lit ce que lit le catalogue.
    assert not hasattr(mcp_server, "_TEMPLATES_DIR")
    listed = _texts(await mcp_server._list_templates())
    assert [t["template"] for t in listed] == ["vues-demo"]  # type: ignore[attr-defined]
    src = _texts(await mcp_server._get_template_yaml("vues-demo"))
    assert "list_views" in src["yaml_content"]  # type: ignore[index]


# ── Galerie : pull ──────────────────────────────────────────────────────────


async def test_pull_tire_les_vues_citees(
    tmp_path: pathlib.Path, remote: dict[str, str], views_fixtures_dir: pathlib.Path
) -> None:
    tpl = await gallery.pull_template(_BASE, "vues-demo", tmp_path)
    assert tpl.list_views == ["backlog", "documentation"]
    for view in ("backlog", "documentation"):
        written = (tmp_path / "vues-demo.views" / f"{view}.yaml").read_bytes()
        assert written == (views_fixtures_dir / "vues-demo.views" / f"{view}.yaml").read_bytes()
    assert (tmp_path / "vues-demo.yaml").exists()
    assert sorted(p.name for p in tmp_path.iterdir()) == ["vues-demo.views", "vues-demo.yaml"]


async def test_pull_vue_manquante_n_ecrit_rien(
    tmp_path: pathlib.Path, remote: dict[str, str]
) -> None:
    del remote[f"{_BASE}/vues-demo.views/documentation.yaml"]
    with pytest.raises(gallery.GalleryError, match="documentation"):
        await gallery.pull_template(_BASE, "vues-demo", tmp_path)
    assert list(tmp_path.iterdir()) == []


async def test_pull_vue_invalide_n_ecrit_rien(
    tmp_path: pathlib.Path, remote: dict[str, str]
) -> None:
    remote[f"{_BASE}/vues-demo.views/backlog.yaml"] = "name: Backlog\n"  # sans levels
    with pytest.raises(TemplateViewError, match="vues-demo.views/backlog.yaml"):
        await gallery.pull_template(_BASE, "vues-demo", tmp_path)
    assert list(tmp_path.iterdir()) == []


async def test_pull_echec_laisse_la_version_installee_intacte(
    tmp_path: pathlib.Path, remote: dict[str, str], views_fixtures_dir: pathlib.Path
) -> None:
    shutil.copytree(views_fixtures_dir, tmp_path, dirs_exist_ok=True)
    before = {p: p.read_bytes() for p in tmp_path.rglob("*") if p.is_file()}
    remote[f"{_BASE}/vues-demo.views/backlog.yaml"] = "name: [oups\n"
    with pytest.raises(TemplateViewError):
        await gallery.pull_template(_BASE, "vues-demo", tmp_path)
    after = {p: p.read_bytes() for p in tmp_path.rglob("*") if p.is_file()}
    assert after == before


async def test_pull_remplace_le_dossier_de_vues(
    tmp_path: pathlib.Path, remote: dict[str, str], views_fixtures_dir: pathlib.Path
) -> None:
    """Le dossier local reflète les vues citées par la version tirée : un fichier
    devenu orphelin ne survit pas à la mise à jour."""
    shutil.copytree(views_fixtures_dir, tmp_path, dirs_exist_ok=True)
    (tmp_path / "vues-demo.views" / "ancienne.yaml").write_text("name: A\nlevels:\n  - in: [x]\n")
    await gallery.pull_template(_BASE, "vues-demo", tmp_path)
    names = sorted(p.name for p in (tmp_path / "vues-demo.views").iterdir())
    assert names == ["backlog.yaml", "documentation.yaml"]


async def test_pull_template_sans_vue_retire_un_ancien_dossier(
    tmp_path: pathlib.Path, remote: dict[str, str], views_fixtures_dir: pathlib.Path
) -> None:
    shutil.copytree(views_fixtures_dir, tmp_path, dirs_exist_ok=True)
    raw = yaml.safe_load(remote[f"{_BASE}/vues-demo.yaml"])
    raw.pop("list_views")
    raw["version"] = 2
    remote[f"{_BASE}/vues-demo.yaml"] = yaml.safe_dump(raw, allow_unicode=True)
    tpl = await gallery.pull_template(_BASE, "vues-demo", tmp_path)
    assert tpl.version == 2 and tpl.list_views == []
    assert not (tmp_path / "vues-demo.views").exists()
    assert sorted(p.name for p in tmp_path.iterdir()) == ["vues-demo.yaml"]
