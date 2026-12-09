"""Archive `.zip` d'un template et de ses vues (ticket T5, lot 2, I7).

Disposition canonique : `<slug>.yaml` à la racine, `<slug>.views/<vue>.yaml` à
côté. Chaque garde est un refus testé : zip-slip, lien symbolique, entrée hors
disposition, dossier imbriqué, tailles et nombre d'entrées bornés, archive
corrompue — et le nom de l'entrée fautive est rendu à l'auteur.
"""

from __future__ import annotations

import io
import stat
import zipfile

import pytest

from docflow.templates import archive
from docflow.templates.archive import (
    ArchiveError,
    ArchiveTooLargeError,
    pack_bundle,
    unpack_bundle,
)

_YAML = "version: 1\ntemplate: tpl\nlabel: T\nlist_views: [bugs]\nfunctional_types: []\n"
_VIEW = "name: Bugs\nlevels:\n  - in: [bug]\n"


def _zip(entries: dict[str, bytes | str], *, mode: int | None = None) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, data in entries.items():
            info = zipfile.ZipInfo(name)
            info.compress_type = zipfile.ZIP_DEFLATED
            if mode is not None:
                info.external_attr = mode << 16
            zf.writestr(info, data)
    return buf.getvalue()


def _refused(data: bytes, entry: str | None = None) -> ArchiveError:
    with pytest.raises(ArchiveError) as exc:
        unpack_bundle(data)
    if entry is not None:
        assert exc.value.entry == entry
    return exc.value


# ── Aller-retour ────────────────────────────────────────────────────────────


def test_pack_puis_unpack_rend_la_disposition_canonique() -> None:
    data = pack_bundle("tpl", _YAML, {"bugs": _VIEW})
    names = sorted(zipfile.ZipFile(io.BytesIO(data)).namelist())
    assert names == ["tpl.views/bugs.yaml", "tpl.yaml"]
    out = unpack_bundle(data)
    assert (out.template_slug, out.yaml_text, out.views) == ("tpl", _YAML, {"bugs": _VIEW})


def test_pack_est_deterministe() -> None:
    assert pack_bundle("tpl", _YAML, {"bugs": _VIEW}) == pack_bundle("tpl", _YAML, {"bugs": _VIEW})


def test_dossier_de_vues_declare_explicitement_accepte() -> None:
    out = unpack_bundle(_zip({"tpl.yaml": _YAML, "tpl.views/": b"", "tpl.views/bugs.yaml": _VIEW}))
    assert out.views == {"bugs": _VIEW}


def test_archive_sans_vue() -> None:
    assert unpack_bundle(_zip({"tpl.yaml": _YAML})).views == {}


# ── Zip-slip et chemins ─────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "name",
    [
        "../tpl.yaml",
        "tpl.views/../../evil.yaml",
        "/etc/tpl.yaml",
        "C:/tpl.yaml",
        "tpl.views\\bugs.yaml",
        "..\\..\\evil.yaml",
        "./tpl.yaml",
        "tpl.views//bugs.yaml",
    ],
)
def test_chemin_dangereux_refuse(name: str) -> None:
    _refused(_zip({"tpl.yaml": _YAML, name: _VIEW}), entry=name)


def test_lien_symbolique_refuse() -> None:
    data = _zip(
        {"tpl.yaml": _YAML, "tpl.views/bugs.yaml": "/etc/passwd"}, mode=stat.S_IFLNK | 0o777
    )
    _refused(data)


def test_entree_chiffree_refusee() -> None:
    data = bytearray(_zip({"tpl.yaml": _YAML}))
    # Bit 0 des drapeaux (chiffrement) dans l'en-tête local ET dans le répertoire central.
    data[6] |= 0x01
    central = data.rfind(b"PK\x01\x02")
    data[central + 8] |= 0x01
    _refused(bytes(data), entry="tpl.yaml")


# ── Disposition ─────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "name",
    ["README.md", "autre.views/bugs.yaml", "tpl.views/bugs.txt", "docs/bugs.yaml", "__MACOSX/x"],
)
def test_entree_hors_disposition_refusee(name: str) -> None:
    err = _refused(_zip({"tpl.yaml": _YAML, name: _VIEW}), entry=name)
    assert "disposition" in str(err)


@pytest.mark.parametrize("name", ["tpl.views/sous/bugs.yaml", "tpl.views/sous/"])
def test_dossier_imbrique_refuse(name: str) -> None:
    err = _refused(_zip({"tpl.yaml": _YAML, name: _VIEW}), entry=name)
    assert "imbriqué" in str(err)


def test_deux_fichiers_racine_refuses() -> None:
    _refused(_zip({"tpl.yaml": _YAML, "autre.yaml": _YAML}))


def test_aucun_fichier_racine_refuse() -> None:
    _refused(_zip({"tpl.views/bugs.yaml": _VIEW}))


def test_nom_de_fichier_racine_hors_regle_refuse() -> None:
    _refused(_zip({"Mon_Tpl.yaml": _YAML}), entry="Mon_Tpl.yaml")


def test_slug_de_vue_valide_avant_tout_usage() -> None:
    for bad in ("Bugs", "a_b", "x"):
        _refused(_zip({"tpl.yaml": _YAML, f"tpl.views/{bad}.yaml": _VIEW}), f"tpl.views/{bad}.yaml")


def test_entree_en_double_refusee() -> None:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("tpl.yaml", _YAML)
        with pytest.warns(UserWarning):
            zf.writestr("tpl.yaml", "version: 2\n")
    _refused(buf.getvalue(), entry="tpl.yaml")


def test_fichier_non_utf8_refuse() -> None:
    _refused(_zip({"tpl.yaml": "é".encode("latin-1")}), entry="tpl.yaml")


# ── Bornes ──────────────────────────────────────────────────────────────────


def test_taille_decompressee_par_fichier_bornee(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(archive, "MAX_ENTRY_BYTES", 1024)
    data = _zip({"tpl.yaml": _YAML, "tpl.views/bugs.yaml": b"#" * 1025})
    with pytest.raises(ArchiveTooLargeError) as exc:
        unpack_bundle(data)
    assert exc.value.entry == "tpl.views/bugs.yaml"


def test_bombe_de_decompression_refusee_sur_l_en_tete() -> None:
    # 2 Mio de zéros compressés en quelques Kio : refusés avant toute lecture.
    data = _zip({"tpl.yaml": _YAML, "tpl.views/bugs.yaml": b"\0" * (2 * 1024 * 1024)})
    assert len(data) < 16 * 1024
    with pytest.raises(ArchiveTooLargeError):
        unpack_bundle(data)


def test_taille_decompressee_totale_bornee(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(archive, "MAX_TOTAL_BYTES", 2048)
    views = {f"tpl.views/v{i}.yaml": b"#" * 900 for i in range(3)}
    with pytest.raises(ArchiveTooLargeError):
        unpack_bundle(_zip({"tpl.yaml": _YAML, **views}))


def test_nombre_d_entrees_borne(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(archive, "MAX_ENTRIES", 3)
    views = {f"tpl.views/v{i}.yaml": _VIEW for i in range(3)}
    with pytest.raises(ArchiveTooLargeError):
        unpack_bundle(_zip({"tpl.yaml": _YAML, **views}))


def test_archive_trop_lourde_refusee(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(archive, "MAX_ARCHIVE_BYTES", 64)
    with pytest.raises(ArchiveTooLargeError):
        unpack_bundle(_zip({"tpl.yaml": _YAML}))


# ── Archive corrompue ───────────────────────────────────────────────────────


@pytest.mark.parametrize("data", [b"", b"pas une archive", b"PK\x03\x04" + b"\0" * 40])
def test_archive_illisible_refusee(data: bytes) -> None:
    assert "corrompue" in str(_refused(data))


def test_archive_tronquee_refusee() -> None:
    data = _zip({"tpl.yaml": _YAML, "tpl.views/bugs.yaml": _VIEW})
    _refused(data[: len(data) // 2])


def test_contenu_altere_refuse_par_le_crc() -> None:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_STORED) as zf:
        zf.writestr("tpl.yaml", _YAML)
    data = bytearray(buf.getvalue())
    pos = data.find(b"label: T")
    data[pos] = ord("X")
    assert "corrompue" in str(_refused(bytes(data)))
