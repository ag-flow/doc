"""Le diff annoncé avant un pull de galerie reflète les vues (ticket T5, lot 2).

Le pull remplace le dossier de vues de la bibliothèque : le diff annonce les vues
nouvelles, modifiées (au sens de l'empreinte I6, la mise en forme n'en est pas
une) et retirées. Il tire et valide les vues comme le pull : une vue manquante ou
invalide est refusée AVANT la confirmation, pas après.
"""

from __future__ import annotations

import pathlib
import shutil

import httpx
import pytest
import yaml
from fastapi import HTTPException

import docflow.templates.router as tr
from docflow.templates import catalog, gallery

_BASE = "https://galerie.example/templates"
_BUGS = "name: Bugs\nlevels:\n  - in: [bug]\n"


@pytest.fixture()
def lib(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch, views_fixtures_dir: pathlib.Path
) -> pathlib.Path:
    dest = tmp_path / "lib"
    shutil.copytree(views_fixtures_dir, dest)
    monkeypatch.setattr(tr, "_TEMPLATES_DIR", dest)
    monkeypatch.setattr(catalog, "TEMPLATES_DIR", dest)
    return dest


@pytest.fixture()
def served(monkeypatch: pytest.MonkeyPatch, lib: pathlib.Path) -> dict[str, str]:
    """Galerie simulée : par défaut, la copie exacte de la bibliothèque locale."""
    pages = {f"{_BASE}/vues-demo.yaml": (lib / "vues-demo.yaml").read_text()}
    for path in (lib / "vues-demo.views").glob("*.yaml"):
        pages[f"{_BASE}/vues-demo.views/{path.name}"] = path.read_text()

    async def _fake_fetch(client: httpx.AsyncClient, url: str) -> str:
        if url not in pages:
            raise gallery.GalleryError(f"HTTP 404 sur {url}")
        return pages[url]

    monkeypatch.setattr(gallery, "_fetch", _fake_fetch)
    return pages


def _remote_version(served: dict[str, str], *, version: int, list_views: list[str]) -> None:
    raw = yaml.safe_load(served[f"{_BASE}/vues-demo.yaml"])
    raw.update(version=version, list_views=list_views)
    served[f"{_BASE}/vues-demo.yaml"] = yaml.safe_dump(raw, allow_unicode=True, sort_keys=False)


async def _diff() -> tr.GalleryPullDiffOut:
    return await tr.diff_gallery_pull(tr.GalleryPullIn(source_url=_BASE, template_slug="vues-demo"))


async def test_diff_identique_n_annonce_aucune_vue(served: dict[str, str]) -> None:
    out = await _diff()
    assert (out.new_views, out.changed_views, out.removed_views) == ([], [], [])


async def test_diff_annonce_vues_nouvelles_modifiees_retirees(served: dict[str, str]) -> None:
    _remote_version(served, version=2, list_views=["backlog", "bugs"])
    served[f"{_BASE}/vues-demo.views/bugs.yaml"] = _BUGS
    served[f"{_BASE}/vues-demo.views/backlog.yaml"] = "name: Backlog v2\nlevels:\n  - in: [epic]\n"
    out = await _diff()
    assert out.new_views == ["bugs"]
    assert out.changed_views == ["backlog"]
    assert out.removed_views == ["documentation"]
    assert (out.new_types, out.new_properties) == ([], [])


async def test_diff_mise_en_forme_seule_n_est_pas_une_modification(
    served: dict[str, str],
) -> None:
    url = f"{_BASE}/vues-demo.views/backlog.yaml"
    parsed = yaml.safe_load(served[url])
    served[url] = yaml.safe_dump(parsed, default_flow_style=True)
    assert (await _diff()).changed_views == []


async def test_diff_vue_distante_manquante_refusee_avant_le_pull(served: dict[str, str]) -> None:
    del served[f"{_BASE}/vues-demo.views/documentation.yaml"]
    with pytest.raises(HTTPException) as exc:
        await _diff()
    assert exc.value.status_code == 502
    assert "documentation.yaml" in str(exc.value.detail)


async def test_diff_vue_distante_invalide_refusee(served: dict[str, str]) -> None:
    served[f"{_BASE}/vues-demo.views/backlog.yaml"] = "name: B\n"
    with pytest.raises(HTTPException) as exc:
        await _diff()
    assert exc.value.status_code == 422
    assert "vues-demo.views/backlog.yaml" in str(exc.value.detail)


async def test_diff_template_non_installe_toutes_les_vues_sont_nouvelles(
    served: dict[str, str], lib: pathlib.Path
) -> None:
    (lib / "vues-demo.yaml").unlink()
    shutil.rmtree(lib / "vues-demo.views")
    out = await _diff()
    assert out.installed_version is None
    assert out.new_views == ["backlog", "documentation"]


async def test_diff_annonce_les_fichiers_locaux_non_cites_que_le_pull_supprimera(
    served: dict[str, str], lib: pathlib.Path
) -> None:
    """Le pull remplace le dossier de vues entier : un fichier `<vue>.yaml` local que
    la version distante ne cite pas disparaît, cité localement ou non."""
    folder = lib / "vues-demo.views"
    (folder / "brouillon.yaml").write_text(_BUGS)  # non cité par le template local
    (folder / "Pas Une Vue.yaml").write_text(_BUGS)  # nom hors règle : pas une vue
    _remote_version(served, version=2, list_views=["backlog"])
    out = await _diff()
    assert out.removed_views == ["brouillon", "documentation"]
    assert out.new_views == [] and out.changed_views == []


async def test_diff_fichier_local_non_cite_que_la_galerie_cite_est_nouveau(
    served: dict[str, str], lib: pathlib.Path
) -> None:
    (lib / "vues-demo.views" / "bugs.yaml").write_text(_BUGS)  # présent, non cité
    _remote_version(served, version=2, list_views=["backlog", "documentation", "bugs"])
    served[f"{_BASE}/vues-demo.views/bugs.yaml"] = _BUGS
    out = await _diff()
    assert (out.new_views, out.removed_views) == (["bugs"], [])
