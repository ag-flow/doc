"""Archive `.zip` d'un template et de ses vues — les flux de fichiers (T5, lot 2, I7).

Le téléversement humain et le téléchargement transportent la disposition au repos
telle quelle : `<slug>.yaml` à la racine et `<slug>.views/<vue>.yaml` à côté. Un
template sans vue circule en `.yaml` seul ; ce module ne sert qu'à l'archive.

Une archive vient de l'extérieur : rien n'en est cru. Avant toute lecture de
contenu, chaque entrée est contrôlée — chemin (zip-slip : `..`, chemin absolu,
séparateur Windows), lien symbolique, chiffrement, doublon, taille annoncée — puis
rangée dans la disposition attendue ; tout le reste est refusé en nommant
l'entrée. Les tailles décompressées (par fichier, totale) et le nombre d'entrées
sont bornés. Rien n'est jamais extrait sur disque : on rend des textes, que
l'appelant valide puis écrit par `library_write`.
"""

from __future__ import annotations

import io
import re
import stat
import zipfile
import zlib
from collections.abc import Mapping
from dataclasses import dataclass

from docflow.documents.slug import validate_document_slug
from docflow.templates.bundle import VIEWS_DIR_SUFFIX
from docflow.templates.models import validate_view_slug

#: Archive reçue (compressée), au plus.
MAX_ARCHIVE_BYTES = 4 * 1024 * 1024
#: Entrées (fichiers et dossiers), au plus.
MAX_ENTRIES = 256
#: Taille décompressée d'un fichier, au plus.
MAX_ENTRY_BYTES = 1024 * 1024
#: Taille décompressée de toute l'archive, au plus.
MAX_TOTAL_BYTES = 8 * 1024 * 1024

#: Date fixe des entrées écrites : une même source donne la même archive.
_EPOCH = (1980, 1, 1, 0, 0, 0)
_DRIVE_RE = re.compile(r"^[A-Za-z]:")
_ENCRYPTED = 0x1


class ArchiveError(ValueError):
    """Archive refusée (422) ; `entry` nomme l'entrée fautive quand il y en a une."""

    def __init__(self, message: str, *, entry: str | None = None) -> None:
        super().__init__(message)
        self.entry = entry


class ArchiveTooLargeError(ArchiveError):
    """Archive au-delà d'une borne de taille ou de nombre d'entrées (413)."""


@dataclass(frozen=True)
class UnpackedBundle:
    """Contenu d'une archive conforme, non encore validé comme template."""

    template_slug: str  # tiré du nom du fichier racine `<slug>.yaml`
    yaml_text: str
    views: dict[str, str]  # tous les fichiers de `<slug>.views/`, slugs déjà validés


def pack_bundle(template_slug: str, yaml_text: str, views: Mapping[str, str]) -> bytes:
    """Archive canonique d'un template et de ses vues (textes tels quels)."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        _write(zf, f"{template_slug}.yaml", yaml_text)
        for view_slug, text in views.items():
            _write(zf, f"{template_slug}{VIEWS_DIR_SUFFIX}/{view_slug}.yaml", text)
    return buf.getvalue()


def _write(zf: zipfile.ZipFile, name: str, text: str) -> None:
    info = zipfile.ZipInfo(name, date_time=_EPOCH)
    info.compress_type = zipfile.ZIP_DEFLATED
    info.external_attr = (stat.S_IFREG | 0o644) << 16
    zf.writestr(info, text.encode("utf-8"))


def unpack_bundle(data: bytes) -> UnpackedBundle:
    """Lit une archive téléversée ; `ArchiveError` au premier écart, rien d'écrit."""
    if len(data) > MAX_ARCHIVE_BYTES:
        raise ArchiveTooLargeError(f"archive trop volumineuse : {MAX_ARCHIVE_BYTES} octets au plus")
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            infos = _checked_entries(zf)
            slug, root, view_entries = _layout(infos)
            yaml_text = _read_text(zf, root)
            views = {view: _read_text(zf, info) for view, info in view_entries.items()}
    except (
        zipfile.BadZipFile,
        zipfile.LargeZipFile,
        EOFError,
        NotImplementedError,
        zlib.error,
    ) as e:
        raise ArchiveError(f"archive .zip illisible ou corrompue : {e}") from e
    return UnpackedBundle(template_slug=slug, yaml_text=yaml_text, views=views)


def _checked_entries(zf: zipfile.ZipFile) -> list[zipfile.ZipInfo]:
    """Contrôles qui ne lisent aucun contenu : nombre, chemins, types, tailles."""
    infos = zf.infolist()
    if len(infos) > MAX_ENTRIES:
        raise ArchiveTooLargeError(f"archive : {len(infos)} entrées, {MAX_ENTRIES} au plus")
    seen: set[str] = set()
    total = 0
    for info in infos:
        name = info.filename
        _check_path(name)
        if name in seen:
            raise ArchiveError("entrée en double dans l'archive", entry=name)
        seen.add(name)
        if stat.S_ISLNK(info.external_attr >> 16):
            raise ArchiveError("lien symbolique refusé", entry=name)
        if info.flag_bits & _ENCRYPTED:
            raise ArchiveError("entrée chiffrée refusée", entry=name)
        _check_size(name, info.file_size)
        total += info.file_size
        if total > MAX_TOTAL_BYTES:
            raise ArchiveTooLargeError(
                f"archive trop volumineuse une fois décompressée : {MAX_TOTAL_BYTES} octets au plus"
            )
    return infos


def _check_path(name: str) -> None:
    """Zip-slip : seul un chemin relatif, à segments nommés, séparé par `/`, passe."""
    if not name or "\\" in name or name.startswith("/") or _DRIVE_RE.match(name):
        raise ArchiveError(
            "chemin refusé : vide, absolu ou avec séparateur Windows", entry=name or None
        )
    if any(part in ("", ".", "..") for part in name.removesuffix("/").split("/")):
        raise ArchiveError("chemin refusé : segment vide, « . » ou « .. »", entry=name)


def _check_size(name: str, size: int) -> None:
    if size > MAX_ENTRY_BYTES:
        raise ArchiveTooLargeError(
            f"fichier trop volumineux une fois décompressé : {MAX_ENTRY_BYTES} octets au plus",
            entry=name,
        )


def _layout(
    infos: list[zipfile.ZipInfo],
) -> tuple[str, zipfile.ZipInfo, dict[str, zipfile.ZipInfo]]:
    """Range les entrées dans la disposition canonique ; tout écart est refusé."""
    root = _root_file(infos)
    slug = root.filename.removesuffix(".yaml")
    views_dir = f"{slug}{VIEWS_DIR_SUFFIX}/"
    views: dict[str, zipfile.ZipInfo] = {}
    for info in infos:
        if info is not root:
            view = _view_entry(info.filename, views_dir)
            if view is not None:
                views[view] = info
    return slug, root, views


def _root_file(infos: list[zipfile.ZipInfo]) -> zipfile.ZipInfo:
    """Le seul fichier admis à la racine : `<slug>.yaml`, slug validé."""
    at_root = [i for i in infos if "/" not in i.filename]
    for info in at_root:
        if not info.filename.endswith(".yaml"):
            raise ArchiveError(
                "entrée hors disposition : seul <template>.yaml est admis à la racine",
                entry=info.filename,
            )
    if len(at_root) != 1:
        raise ArchiveError(
            "l'archive doit contenir exactement un fichier <template>.yaml à la racine"
            f" (trouvé : {len(at_root)})"
        )
    root = at_root[0]
    try:
        validate_document_slug(root.filename.removesuffix(".yaml"), "nom du fichier racine")
    except ValueError as e:
        raise ArchiveError(str(e), entry=root.filename) from e
    return root


def _view_entry(name: str, views_dir: str) -> str | None:
    """Slug de la vue portée par une entrée de `views_dir` ; None pour le dossier."""
    if name == views_dir:
        return None
    if not name.startswith(views_dir):
        raise ArchiveError(
            f"entrée hors disposition : attendu <template>.yaml et {views_dir}<vue>.yaml",
            entry=name,
        )
    file = name.removeprefix(views_dir)
    if "/" in file:
        raise ArchiveError(
            f"dossier imbriqué refusé : les vues sont à plat dans {views_dir}", entry=name
        )
    if not file.endswith(".yaml"):
        raise ArchiveError(
            "entrée hors disposition : une vue est un fichier <vue>.yaml", entry=name
        )
    try:
        return validate_view_slug(file.removesuffix(".yaml"))
    except ValueError as e:
        raise ArchiveError(f"nom de vue refusé : {e}", entry=name) from e


def _read_text(zf: zipfile.ZipFile, info: zipfile.ZipInfo) -> str:
    """Contenu d'une entrée, lecture bornée (ne croit pas la taille annoncée)."""
    with zf.open(info) as fh:
        data = fh.read(MAX_ENTRY_BYTES + 1)
    _check_size(info.filename, len(data))
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError as e:
        raise ArchiveError("fichier illisible : encodage UTF-8 attendu", entry=info.filename) from e
