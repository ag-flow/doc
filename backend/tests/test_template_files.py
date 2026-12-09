"""Flux de fichiers et surfaces de la bibliothèque de templates (T5, lot 2).

Téléversement multipart : `.yaml` seul ou `.zip` en disposition canonique, tout
validé avant d'écrire ; téléchargement : `.zip` si le template cite des vues,
`.yaml` seul sinon. Suppression du dossier de vues avec le template ; listing
(REST, MCP) qui annonce `list_views` ; export JSON (REST, MCP) qui embarque les vues.
"""

from __future__ import annotations

import io
import json
import pathlib
import shutil
import zipfile
from types import SimpleNamespace
from typing import Any

import pytest
import yaml
from fastapi import HTTPException, UploadFile
from structlog.testing import capture_logs

import docflow.templates.router as tr
from docflow.mcp.server import _TOOLS, _export_template, _list_templates
from docflow.templates import archive, catalog, files_router
from docflow.templates.archive import pack_bundle


class _NoBlocks:
    async def fetch(self, *_: object) -> list[Any]:
        return []


_REQ: Any = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(pool=_NoBlocks())))


@pytest.fixture()
def lib(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch, views_fixtures_dir: pathlib.Path
) -> pathlib.Path:
    dest = tmp_path / "lib"
    shutil.copytree(views_fixtures_dir, dest)
    monkeypatch.setattr(tr, "_TEMPLATES_DIR", dest)
    monkeypatch.setattr(catalog, "TEMPLATES_DIR", dest)
    return dest


def _copy(lib: pathlib.Path, slug: str, **changes: object) -> tuple[str, dict[str, str]]:
    """YAML du template figé sous un autre slug, et ses vues."""
    raw = yaml.safe_load((lib / "vues-demo.yaml").read_text(encoding="utf-8"))
    raw.update(template=slug, **changes)
    views = {p.stem: p.read_text() for p in sorted((lib / "vues-demo.views").glob("*.yaml"))}
    return yaml.safe_dump(raw, allow_unicode=True, sort_keys=False), views


def _snapshot(root: pathlib.Path) -> list[str]:
    return sorted(str(p.relative_to(root)) for p in root.rglob("*"))


async def _upload(name: str, data: bytes) -> Any:
    return await files_router.upload_template(UploadFile(io.BytesIO(data), filename=name))


async def _upload_refused(name: str, data: bytes, status: int) -> HTTPException:
    with pytest.raises(HTTPException) as exc:
        await _upload(name, data)
    assert exc.value.status_code == status
    return exc.value


# ── Téléversement ───────────────────────────────────────────────────────────


async def test_upload_zip_installe_template_et_vues(lib: pathlib.Path) -> None:
    text, views = _copy(lib, "vues-zip")
    out = await _upload("vues-zip.zip", pack_bundle("vues-zip", text, views))
    assert out.template == "vues-zip" and out.list_views == ["backlog", "documentation"]
    assert out.warnings == []
    bundle = catalog.find_bundle("vues-zip")
    assert {s: v.content for s, v in bundle.views.items()} == views


async def test_upload_yaml_seul_sans_vue_non_regression(lib: pathlib.Path) -> None:
    text, _ = _copy(lib, "sans-vue", list_views=[])
    out = await _upload("n-importe-quel-nom.yaml", text.encode())
    assert (out.template, out.list_views) == ("sans-vue", [])
    assert (lib / "sans-vue.yaml").read_text() == text


async def test_upload_yaml_qui_cite_des_vues_refuse_en_nommant_le_fichier(
    lib: pathlib.Path,
) -> None:
    text, _ = _copy(lib, "cp")
    err = await _upload_refused("cp.yaml", text.encode(), 422)
    assert err.detail["file"] == "cp.views/backlog.yaml"  # type: ignore[index]
    assert not (lib / "cp.yaml").exists()


async def test_upload_zip_fichier_non_cite_ignore_avec_avertissement(lib: pathlib.Path) -> None:
    text, views = _copy(lib, "vues-zip")
    data = pack_bundle("vues-zip", text, {**views, "brouillon": views["backlog"]})
    with capture_logs() as cap:
        out = await _upload("vues-zip.zip", data)
    assert out.warnings and "vues-zip.views/brouillon.yaml" in out.warnings[0]
    assert any(e["event"] == "template_list_view_file_not_cited" for e in cap)
    assert not (lib / "vues-zip.views" / "brouillon.yaml").exists()


async def test_upload_zip_racine_mal_nommee_refuse(lib: pathlib.Path) -> None:
    text, views = _copy(lib, "vues-zip")
    before = _snapshot(lib)
    err = await _upload_refused("x.zip", pack_bundle("autre-nom", text, views), 422)
    assert "vues-zip.yaml" in str(err.detail)
    assert _snapshot(lib) == before


async def test_upload_zip_vue_invalide_rien_n_est_ecrit(lib: pathlib.Path) -> None:
    text, views = _copy(lib, "vues-zip")
    before = _snapshot(lib)
    data = pack_bundle("vues-zip", text, {**views, "backlog": "name: B\n"})
    err = await _upload_refused("vues-zip.zip", data, 422)
    assert err.detail["file"] == "vues-zip.views/backlog.yaml"  # type: ignore[index]
    assert _snapshot(lib) == before


async def test_upload_zip_slip_refuse_rien_hors_de_la_bibliotheque(lib: pathlib.Path) -> None:
    text, _ = _copy(lib, "vues-zip", list_views=[])
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("vues-zip.yaml", text)
        zf.writestr("../../evasion.yaml", "x: 1\n")
    before = _snapshot(lib.parent)
    err = await _upload_refused("vues-zip.zip", buf.getvalue(), 422)
    assert err.detail["entry"] == "../../evasion.yaml"  # type: ignore[index]
    assert _snapshot(lib.parent) == before


async def test_upload_trop_lourd_413(lib: pathlib.Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(archive, "MAX_ARCHIVE_BYTES", 32)
    text, _ = _copy(lib, "lourd", list_views=[])
    await _upload_refused("lourd.yaml", text.encode(), 413)


async def test_upload_bombe_413(lib: pathlib.Path) -> None:
    text, _ = _copy(lib, "bombe", list_views=["bugs"])
    data = pack_bundle("bombe", text, {"bugs": "#" * (2 * 1024 * 1024)})
    await _upload_refused("bombe.zip", data, 413)
    assert not (lib / "bombe.yaml").exists()


async def test_upload_extension_inconnue_415(lib: pathlib.Path) -> None:
    await _upload_refused("modele.json", b"{}", 415)


async def test_upload_yaml_non_utf8_422(lib: pathlib.Path) -> None:
    await _upload_refused("x.yaml", "é".encode("latin-1"), 422)


async def test_upload_slug_deja_installe_409(lib: pathlib.Path) -> None:
    text, views = _copy(lib, "vues-demo")
    await _upload_refused("vues-demo.zip", pack_bundle("vues-demo", text, views), 409)


# ── Téléchargement ──────────────────────────────────────────────────────────


async def test_download_zip_quand_le_template_cite_des_vues(lib: pathlib.Path) -> None:
    resp = await files_router.download_template("vues-demo")
    assert resp.media_type == "application/zip"
    assert resp.headers["content-disposition"] == 'attachment; filename="vues-demo.zip"'
    out = archive.unpack_bundle(bytes(resp.body))
    assert out.yaml_text == (lib / "vues-demo.yaml").read_text()
    assert set(out.views) == {"backlog", "documentation"}


async def test_download_yaml_seul_sans_vue(lib: pathlib.Path) -> None:
    text, _ = _copy(lib, "sans-vue", list_views=[])
    (lib / "sans-vue.yaml").write_text(text)
    resp = await files_router.download_template("sans-vue")
    assert resp.media_type == "application/yaml"
    assert resp.headers["content-disposition"] == 'attachment; filename="sans-vue.yaml"'
    assert bytes(resp.body).decode() == text


async def test_download_puis_upload_aller_retour(lib: pathlib.Path) -> None:
    data = bytes((await files_router.download_template("vues-demo")).body)
    (lib / "vues-demo.yaml").unlink()
    shutil.rmtree(lib / "vues-demo.views")
    out = await _upload("vues-demo.zip", data)
    assert out.list_views == ["backlog", "documentation"]


async def test_download_vue_manquante_422(lib: pathlib.Path) -> None:
    (lib / "vues-demo.views" / "backlog.yaml").unlink()
    with pytest.raises(HTTPException) as exc:
        await files_router.download_template("vues-demo")
    assert exc.value.status_code == 422
    assert exc.value.detail["file"] == "vues-demo.views/backlog.yaml"  # type: ignore[index]


async def test_download_inconnu_404(lib: pathlib.Path) -> None:
    with pytest.raises(HTTPException) as exc:
        await files_router.download_template("inconnu")
    assert exc.value.status_code == 404


# ── Suppression, listing, export ────────────────────────────────────────────


async def test_delete_supprime_aussi_le_dossier_de_vues(lib: pathlib.Path) -> None:
    await tr.delete_template("vues-demo", _REQ, None)
    assert not (lib / "vues-demo.yaml").exists()
    assert not (lib / "vues-demo.views").exists()
    assert [p.name for p in lib.iterdir()] == []


async def test_listing_rest_annonce_list_views(lib: pathlib.Path) -> None:
    listed = {t.template: t for t in await tr.list_templates(_REQ)}
    assert listed["vues-demo"].list_views == ["backlog", "documentation"]


async def test_listing_mcp_annonce_list_views(lib: pathlib.Path) -> None:
    listed = json.loads((await _list_templates())[0].text)
    assert listed[0]["list_views"] == ["backlog", "documentation"]
    tool = next(t for t in _TOOLS if t.name == "list_templates")
    assert "list_views" in (tool.description or "")


async def test_export_rest_et_mcp_embarquent_les_vues(lib: pathlib.Path) -> None:
    resp = await tr.export_template("vues-demo")
    payload = json.loads(bytes(resp.body))
    assert payload["list_views"] == ["backlog", "documentation"]
    assert payload["views"]["backlog"] == (lib / "vues-demo.views" / "backlog.yaml").read_text()
    assert "requires" in payload
    # Le MCP rend le même payload : un seul contrat d'export.
    assert json.loads((await _export_template("vues-demo"))[0].text) == payload
    tool = next(t for t in _TOOLS if t.name == "export_template")
    assert "views" in (tool.description or "")


async def test_export_vue_manquante_refuse_au_lieu_de_la_perdre(lib: pathlib.Path) -> None:
    (lib / "vues-demo.views" / "documentation.yaml").unlink()
    with pytest.raises(HTTPException) as exc:
        await tr.export_template("vues-demo")
    assert exc.value.status_code == 422
    assert exc.value.detail["file"] == "vues-demo.views/documentation.yaml"  # type: ignore[index]
    out = json.loads((await _export_template("vues-demo"))[0].text)
    assert out["error_code"] == "invalid"
    assert out["error_detail"]["file"] == "vues-demo.views/documentation.yaml"
