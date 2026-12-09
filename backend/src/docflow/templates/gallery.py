from __future__ import annotations

import asyncio
import pathlib
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import TypedDict

import httpx
import structlog
import yaml

from docflow.net.ssrf import SSRFError, validate_public_url
from docflow.templates.bundle import VIEWS_DIR_SUFFIX, parse_view, view_fingerprint
from docflow.templates.inheritance import resolve
from docflow.templates.library_write import write_template_files
from docflow.templates.models import Template

log = structlog.get_logger(__name__)

_TIMEOUT = 15.0

# Même regex que `remote/schemas.py::_SLUG_RE` — un slug de template ne doit
# jamais pouvoir contenir de séparateur de chemin (`/`, `..`, etc.).
_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,78}[a-z0-9]$")


class GalleryError(Exception):
    pass


class RemoteTemplateData(TypedDict):
    template: str
    label: str
    version: int
    type_slugs: list[str]
    concrete_types: int


async def _fetch(client: httpx.AsyncClient, url: str) -> str:
    try:
        await validate_public_url(url)
        # follow_redirects=False : une redirection pourrait viser un hôte interne
        # non revalidé (contournement SSRF). Une source de galerie sert du contenu
        # statique en raw HTTP ; suivre les redirections n'est pas nécessaire.
        resp = await client.get(url, timeout=_TIMEOUT, follow_redirects=False)
        resp.raise_for_status()
        return resp.text
    except SSRFError as e:
        raise GalleryError(f"URL refusée : {e}") from e
    except httpx.HTTPStatusError as e:
        raise GalleryError(f"HTTP {e.response.status_code} sur {url}") from e
    except httpx.RequestError as e:
        raise GalleryError(f"Impossible de contacter {url} : {e}") from e


def _parse_tpl(yaml_text: str) -> tuple[Template, list[str]]:
    raw = yaml.safe_load(yaml_text)
    tpl = Template.model_validate(raw)
    resolved = resolve(tpl)
    return tpl, [r.slug for r in resolved]


async def _fetch_one(client: httpx.AsyncClient, base: str, slug: str) -> RemoteTemplateData | None:
    try:
        yaml_text = await _fetch(client, f"{base}/{slug}.yaml")
        tpl, type_slugs = _parse_tpl(yaml_text)
        return RemoteTemplateData(
            template=tpl.template,
            label=tpl.label,
            version=tpl.version,
            type_slugs=type_slugs,
            concrete_types=len(type_slugs),
        )
    except Exception:
        log.warning("gallery_template_fetch_error", slug=slug, exc_info=True)
        return None


async def fetch_gallery(source_url: str) -> list[RemoteTemplateData]:
    """Lit toc.txt puis charge les métadonnées de chaque template en parallèle."""
    base = source_url.rstrip("/")
    async with httpx.AsyncClient() as client:
        toc = await _fetch(client, f"{base}/toc.txt")
        slugs = [
            line.strip() for line in toc.splitlines() if line.strip() and not line.startswith("#")
        ]
        results = await asyncio.gather(*[_fetch_one(client, base, s) for s in slugs])
    return [r for r in results if r is not None]


@dataclass(frozen=True)
class RemoteBundle:
    """Un template de la galerie et les vues qu'il cite, tirés et validés."""

    yaml_text: str
    template: Template
    views: dict[str, str]


async def fetch_bundle(source_url: str, template_slug: str) -> RemoteBundle:
    """Télécharge un template et ses vues, et valide le tout SANS rien écrire.

    Partagé par le diff (avant confirmation) et le pull : une vue manquante ou
    invalide est refusée dès le diff, pas après que l'utilisateur a confirmé."""
    if not _SLUG_RE.match(template_slug):
        raise ValueError(f"template_slug invalide : {template_slug!r}")
    base = source_url.rstrip("/")
    async with httpx.AsyncClient() as client:
        yaml_text = await _fetch(client, f"{base}/{template_slug}.yaml")
        tpl = Template.model_validate(yaml.safe_load(yaml_text))
        if tpl.template != template_slug:
            raise ValueError(
                f"le slug du YAML téléchargé ({tpl.template!r}) ne correspond pas "
                f"au slug demandé ({template_slug!r})"
            )
        # `list_views` est validé par regex par le modèle : chaque slug est sûr
        # dans une URL avant même d'y être placé.
        views: dict[str, str] = {}
        for view_slug in tpl.list_views:
            url = f"{base}/{template_slug}{VIEWS_DIR_SUFFIX}/{view_slug}.yaml"
            text = await _fetch(client, url)
            parse_view(template_slug, view_slug, text)
            views[view_slug] = text
    return RemoteBundle(yaml_text=yaml_text, template=tpl, views=views)


def diff_views(
    local: Mapping[str, str], remote: Mapping[str, str], on_disk: Iterable[str] = ()
) -> tuple[list[str], list[str], list[str]]:
    """(nouvelles, modifiées, retirées) : ce qu'un pull ferait du dossier de vues.

    `local` : vues citées par le template installé ; `on_disk` : toutes les vues du
    dossier local, citées ou non. Le pull remplace le dossier entier : toute vue
    locale que la version distante ne cite pas est retirée. « Modifiée » compare les
    empreintes I6 : une mise en forme différente du même contenu n'en est pas une,
    une vue locale illisible en est toujours une."""
    new = sorted(slug for slug in remote if slug not in local)
    changed = sorted(
        slug
        for slug in remote
        if slug in local and view_fingerprint(local[slug]) != view_fingerprint(remote[slug])
    )
    removed = sorted((set(local) | set(on_disk)) - set(remote))
    return new, changed, removed


async def pull_template(
    source_url: str, template_slug: str, templates_dir: pathlib.Path
) -> Template:
    """Télécharge un template YAML et les vues qu'il cite, puis les sauvegarde.

    Tout est tiré et validé AVANT la première écriture : une vue manquante ou
    invalide refuse le template entier et laisse la bibliothèque telle quelle."""
    remote = await fetch_bundle(source_url, template_slug)
    write_template_files(templates_dir, template_slug, remote.yaml_text, remote.views)
    log.info(
        "gallery_template_pulled",
        template=template_slug,
        version=remote.template.version,
        list_views=len(remote.views),
    )
    return remote.template
