from __future__ import annotations

import asyncio
import json
import pathlib
import re
import uuid as _uuid
from datetime import datetime

import structlog
import yaml
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import PlainTextResponse, Response
from pydantic import BaseModel, Field, HttpUrl, field_validator

from docflow.auth.deps import (
    require_api_key_admin_write,
    require_authenticated,
    require_superadmin_write,
)
from docflow.templates import catalog, library_ops
from docflow.templates.bundle import TemplateViewError, load_bundle
from docflow.templates.envelope import export_payload, stored_view_slugs, stored_view_texts
from docflow.templates.gallery import (
    GalleryError,
    RemoteTemplateData,
    diff_views,
    fetch_bundle,
    fetch_gallery,
    pull_template,
)
from docflow.templates.importer import (
    ConcurrentImportError,
    ImportConflictError,
    MissingTemplateDependencyError,
    UnresolvedTargetTypeError,
    VersionConflictError,
    run_import,
)
from docflow.templates.inheritance import InheritanceCycleError, resolve
from docflow.templates.library_http import library_errors
from docflow.templates.library_schemas import (
    TemplateInfo,
    TemplateUploadIn,
    TemplateYamlBody,
    template_info,
)
from docflow.templates.library_write import delete_template_files
from docflow.templates.list_view_plan import ListViewDecisionError, ListViewDecisions
from docflow.templates.list_view_schemas import (
    REQUIRE_DECISIONS_DESCRIPTION,
    ListViewPlanItemOut,
    decision_error_detail,
    plan_out,
    view_error_detail,
)
from docflow.templates.models import Template
from docflow.workspaces.access import require_ws_access

log = structlog.get_logger(__name__)

_TEMPLATES_DIR = pathlib.Path(__file__).parent.parent.parent.parent / "templates"

# Même regex que `remote/schemas.py::_SLUG_RE` / `templates/gallery.py::_SLUG_RE`.
_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,78}[a-z0-9]$")

router = APIRouter(tags=["templates"])

_Auth = Depends(require_authenticated)
# Bibliothèque commune à toute l'instance, galerie qui fait télécharger au serveur
# une URL de l'appelant : réservées aux admins (ticket 86c3367a).
_Admin = Depends(require_superadmin_write)


def library_dir() -> pathlib.Path:
    """Bibliothèque des routes REST de templates, lue à l'appel (déplaçable en test)."""
    return _TEMPLATES_DIR


class ImportTemplateIn(BaseModel):
    model_config = {"extra": "forbid"}

    template: str
    dry_run: bool = False
    # Réponses aux questions du plan de vues (T5), vue par vue ; absentes = défaut
    # (garder une vue différente, remettre une vue supprimée).
    list_view_decisions: ListViewDecisions = Field(default_factory=dict)
    # Vrai depuis l'interface : aucun défaut ne répond à la place de l'utilisateur.
    require_list_view_decisions: bool = Field(
        default=False, description=REQUIRE_DECISIONS_DESCRIPTION
    )


class ImportResultOut(BaseModel):
    applied: bool
    no_op: bool
    adds: int
    soft_updates: int
    # Plan bloc × vue des vues de liste du template (T5), appliqué ou annoncé.
    list_view_plan: list[ListViewPlanItemOut] = Field(default_factory=list)


class WorkspaceTemplateOut(BaseModel):
    """Template global dont un workspace est issu + la version importée."""

    template: str
    version: int
    imported_at: datetime


class RemoteTemplateInfo(BaseModel):
    template: str
    label: str
    version: int
    type_slugs: list[str]
    concrete_types: int
    installed: bool
    update_available: bool


class GalleryConfigOut(BaseModel):
    default_url: str | None


class GalleryPullIn(BaseModel):
    model_config = {"extra": "forbid"}

    source_url: str
    template_slug: str

    @field_validator("template_slug")
    @classmethod
    def _validate_template_slug(cls, v: str) -> str:
        if not _SLUG_RE.match(v):
            raise ValueError("template_slug : minuscules, chiffres, tirets, 2-80 chars")
        return v


class GallerySourceIn(BaseModel):
    model_config = {"extra": "forbid"}

    label: str
    url: HttpUrl


class GallerySourceOut(BaseModel):
    id: _uuid.UUID | None  # None = source "builtin" issue de l'env
    label: str
    url: str
    builtin: bool = False


def load_templates(templates_dir: pathlib.Path) -> list[TemplateInfo]:
    """Scanne templates_dir/*.yaml, ignore les fichiers illisibles/invalides."""
    result: list[TemplateInfo] = []
    if not templates_dir.exists():
        return result
    for yaml_file in sorted(templates_dir.glob("*.yaml")):
        try:
            with yaml_file.open() as f:
                raw = yaml.safe_load(f)
            tpl = Template.model_validate(raw)
            result.append(template_info(tpl, resolve(tpl), yaml_file.name))
        except Exception:
            log.warning("template_load_error", file=yaml_file.name, exc_info=True)
    return result


def _find_template_file(template_slug: str) -> pathlib.Path:
    with library_errors():
        return catalog.find_template_file(template_slug, _TEMPLATES_DIR)


# Blocs (tous workspaces) portés par un type issu de chaque template — le
# listing annonce l'usage réel, la suppression s'appuie sur la même requête.
_BLOCKS_BY_TEMPLATE = """
SELECT ft.source_template, w.slug AS ws_slug, b.label
FROM data_block b
JOIN functional_type ft ON ft.id = b.functional_type_ref
JOIN workspace w ON w.workspace_technical_key = b.workspace_technical_key
WHERE ft.source_template IS NOT NULL
ORDER BY w.slug, b.label
"""


@router.get("/templates", response_model=list[TemplateInfo])
async def list_templates(request: Request, _: None = _Auth) -> list[TemplateInfo]:
    templates = load_templates(_TEMPLATES_DIR)
    rows = await request.app.state.pool.fetch(_BLOCKS_BY_TEMPLATE)
    counts: dict[str, int] = {}
    for r in rows:
        counts[r["source_template"]] = counts.get(r["source_template"], 0) + 1
    for tpl in templates:
        tpl.blocks_count = counts.get(tpl.template, 0)
    return templates


# ── Galerie distante ────────────────────────────────────────────────────────
# Ces routes sont déclarées AVANT les routes paramétriques ({template_slug})
# pour éviter toute capture ambiguë.

# -- Sources enregistrées --


@router.get("/templates/gallery/sources", response_model=list[GallerySourceOut])
async def list_gallery_sources(
    request: Request,
    _: None = _Admin,
) -> list[GallerySourceOut]:
    """Liste les sources de galerie enregistrées + la source env si non dupliquée."""
    pool = request.app.state.pool
    rows = await pool.fetch("SELECT id, label, url FROM gallery_source ORDER BY created_at")
    result: list[GallerySourceOut] = [
        GallerySourceOut(id=row["id"], label=row["label"], url=row["url"]) for row in rows
    ]
    default_url = request.app.state.settings.gallery_url
    if default_url and not any(s.url == default_url for s in result):
        result.insert(0, GallerySourceOut(id=None, label="(défaut)", url=default_url, builtin=True))
    return result


@router.post("/templates/gallery/sources", response_model=GallerySourceOut, status_code=201)
async def add_gallery_source(
    body: GallerySourceIn,
    request: Request,
    _: None = _Admin,
) -> GallerySourceOut:
    pool = request.app.state.pool
    url_str = str(body.url)
    exists = await pool.fetchval("SELECT 1 FROM gallery_source WHERE url = $1", url_str)
    if exists:
        raise HTTPException(status_code=409, detail="cette source est déjà enregistrée")
    try:
        row = await pool.fetchrow(
            "INSERT INTO gallery_source (label, url) VALUES ($1, $2) RETURNING id, label, url",
            body.label,
            url_str,
        )
    except Exception as e:
        raise HTTPException(status_code=422, detail=str(e)) from e
    assert row is not None
    log.info("gallery_source_added", url=url_str)
    return GallerySourceOut(id=row["id"], label=row["label"], url=row["url"])


@router.delete("/templates/gallery/sources/{source_id}", status_code=204)
async def delete_gallery_source(
    source_id: _uuid.UUID,
    request: Request,
    _: None = _Admin,
) -> None:
    pool = request.app.state.pool
    deleted = await pool.fetchval(
        "DELETE FROM gallery_source WHERE id = $1 RETURNING id", source_id
    )
    if not deleted:
        raise HTTPException(status_code=404, detail="source introuvable")
    log.info("gallery_source_deleted", id=str(source_id))


# -- Config & fetch --


@router.get("/templates/gallery/config", response_model=GalleryConfigOut)
async def gallery_config(
    request: Request,
    _: None = _Admin,
) -> GalleryConfigOut:
    """Retourne l'URL de galerie configurée dans l'env (GALLERY_URL), ou null."""
    return GalleryConfigOut(default_url=request.app.state.settings.gallery_url)


@router.get("/templates/gallery", response_model=list[RemoteTemplateInfo])
async def list_gallery(
    source_url: str = Query(..., description="URL de base de la galerie distante"),
    _: None = _Admin,
) -> list[RemoteTemplateInfo]:
    """Lit toc.txt + les YAMLs distants et les compare aux templates locaux."""
    try:
        remote = await fetch_gallery(source_url)
    except GalleryError as e:
        raise HTTPException(status_code=502, detail=str(e)) from e

    local: dict[str, TemplateInfo] = {t.template: t for t in load_templates(_TEMPLATES_DIR)}

    result: list[RemoteTemplateInfo] = []
    r: RemoteTemplateData
    for r in remote:
        loc = local.get(r["template"])
        result.append(
            RemoteTemplateInfo(
                template=r["template"],
                label=r["label"],
                version=r["version"],
                type_slugs=r["type_slugs"],
                concrete_types=r["concrete_types"],
                installed=loc is not None,
                update_available=loc is not None and loc.version < r["version"],
            )
        )
    return result


class GalleryPullDiffOut(BaseModel):
    template: str
    installed_version: int | None
    remote_version: int
    new_types: list[str]
    # Propriétés ajoutées aux types déjà installés : « type.prop ».
    new_properties: list[str]
    # Vues de liste (T5) : le pull remplace le dossier de vues de la bibliothèque.
    # « Modifiée » = empreinte différente (la mise en forme seule n'en est pas une).
    new_views: list[str] = Field(default_factory=list)
    changed_views: list[str] = Field(default_factory=list)
    removed_views: list[str] = Field(default_factory=list)


@router.post("/templates/gallery/pull/diff", response_model=GalleryPullDiffOut)
async def diff_gallery_pull(
    body: GalleryPullIn,
    _: None = _Admin,
) -> GalleryPullDiffOut:
    """Ce que la mise à jour changerait — AVANT de confirmer (aucune écriture).

    Les vues sont tirées et validées comme par le pull : une vue manquante ou
    invalide est refusée ici, pas après la confirmation."""
    try:
        remote = await fetch_bundle(body.source_url, body.template_slug)
    except GalleryError as e:
        raise HTTPException(status_code=502, detail=str(e)) from e
    except Exception as e:
        raise HTTPException(status_code=422, detail=f"Template invalide : {e}") from e

    remote_tpl = remote.template
    remote_types = {r.slug: r for r in resolve(remote_tpl)}
    local = {t.template: t for t in load_templates(_TEMPLATES_DIR)}.get(body.template_slug)
    local_types: dict[str, set[str]] = {}
    local_views: dict[str, str] = {}
    installed_version: int | None = None
    if local is not None:
        installed_version = local.version
        yaml_file = _find_template_file(body.template_slug)
        with yaml_file.open() as f:
            local_tpl = Template.model_validate(yaml.safe_load(f))
        for r in resolve(local_tpl):
            local_types[r.slug] = {p.slug for p in r.properties}
        local_views = stored_view_texts(yaml_file, local_tpl)

    new_types = sorted(slug for slug in remote_types if slug not in local_types)
    new_properties = sorted(
        f"{slug}.{p.slug}"
        for slug, r in remote_types.items()
        if slug in local_types
        for p in r.properties
        if p.slug not in local_types[slug]
    )
    # Le pull réécrit `<slug>.views/` en entier : les fichiers non cités en partent aussi.
    on_disk = stored_view_slugs(_TEMPLATES_DIR, body.template_slug)
    new_views, changed_views, removed_views = diff_views(local_views, remote.views, on_disk)
    return GalleryPullDiffOut(
        template=body.template_slug,
        installed_version=installed_version,
        remote_version=remote_tpl.version,
        new_types=new_types,
        new_properties=new_properties,
        new_views=new_views,
        changed_views=changed_views,
        removed_views=removed_views,
    )


@router.post("/templates/gallery/pull", response_model=TemplateInfo)
async def pull_from_gallery(
    body: GalleryPullIn,
    _: None = _Admin,
) -> TemplateInfo:
    """Télécharge un template depuis la galerie et le sauvegarde localement."""
    try:
        tpl = await pull_template(body.source_url, body.template_slug, _TEMPLATES_DIR)
    except GalleryError as e:
        raise HTTPException(status_code=502, detail=str(e)) from e
    except Exception as e:
        raise HTTPException(status_code=422, detail=f"Template invalide : {e}") from e

    return template_info(tpl, resolve(tpl), f"{tpl.template}.yaml")


# ── Templates locaux (CRUD) ─────────────────────────────────────────────────


@router.get("/templates/{template_slug}/yaml", response_class=PlainTextResponse)
async def get_template_yaml(
    template_slug: str,
    _: None = _Auth,
) -> str:
    yaml_file = _find_template_file(template_slug)
    return yaml_file.read_text()


@router.get("/templates/{template_slug}/export")
async def export_template(template_slug: str, _: None = _Auth) -> Response:
    """Export APLATI du template (héritage résolu), en JSON téléchargeable.

    Snapshot fidèle de l'état une fois l'héritage résolu — tel qu'il vit après
    import : chaque type concret (les `abstract` exclus) porte toutes ses
    propriétés directement, et son `parent` (hiérarchie) ; `requires`,
    `list_views` et le contenu des vues (`views`) l'accompagnent. Ce n'est pas un
    aller-retour mécanique : reconstruire l'héritage à partir de l'export est un
    travail d'interprétation (cf. fiche 45d5da21).
    """
    yaml_file = _find_template_file(template_slug)
    try:
        bundle = load_bundle(yaml_file)  # vue absente ou invalide : refus motivé
        resolved = resolve(bundle.template)
    except TemplateViewError as e:
        raise HTTPException(status_code=422, detail=view_error_detail(e)) from e
    except Exception as e:  # YAML illisible / héritage incohérent → 422 explicite
        raise HTTPException(status_code=422, detail=f"template non résolvable : {e}") from e

    body = json.dumps(export_payload(bundle, resolved), ensure_ascii=False, indent=2)
    return Response(
        content=body,
        media_type="application/json",
        headers={"Content-Disposition": f'attachment; filename="{bundle.template.template}.json"'},
    )


@router.post("/templates", response_model=TemplateInfo, status_code=201)
async def create_template_from_upload(
    body: TemplateUploadIn,
    _: None = _Admin,
) -> TemplateInfo:
    """Installe un nouveau template global depuis un payload YAML uploadé.

    Le payload est le modèle NATIF (héritage non résolu, tel qu'il vit dans un
    repo source), avec `views` = {slug: YAML} s'il cite des vues de liste. Tout est
    validé (YAML, slug, héritage, vues) AVANT d'écrire dans le répertoire des
    templates globaux — il devient dès lors importable comme les autres
    (list_templates, galerie, import_template). Création seule : si un template
    porte déjà ce slug, le mettre à jour via PUT /templates/{slug}/yaml (409 sinon).
    """
    with library_errors():
        done = await asyncio.to_thread(
            library_ops.create_template, _TEMPLATES_DIR, body.yaml_content, body.views
        )
    return template_info(done.template, done.resolved, done.path.name)


@router.put("/templates/{template_slug}/yaml", response_model=TemplateInfo)
async def update_template_yaml(
    template_slug: str,
    body: TemplateYamlBody,
    _: None = _Admin,
) -> TemplateInfo:
    """Remplace un template installé. `views` absente : les fichiers de vues
    restent tels quels ; présente : le dossier de vues devient exactement elle."""
    with library_errors():
        done = await asyncio.to_thread(
            library_ops.update_template,
            _TEMPLATES_DIR,
            template_slug,
            body.yaml_content,
            body.views,
        )
    return template_info(done.template, done.resolved, done.path.name)


@router.delete("/templates/{template_slug}", status_code=204)
async def delete_template(
    template_slug: str,
    request: Request,
    _: None = _Admin,
) -> None:
    yaml_file = _find_template_file(template_slug)
    # Refus motivé : des blocs (dans n'importe quel workspace) reposent sur les
    # types de ce template — la liste est retournée, pas seulement un compte.
    rows = await request.app.state.pool.fetch(
        "SELECT w.slug AS ws_slug, b.label FROM data_block b "
        "JOIN functional_type ft ON ft.id = b.functional_type_ref "
        "JOIN workspace w ON w.workspace_technical_key = b.workspace_technical_key "
        "WHERE ft.source_template = $1 ORDER BY w.slug, b.label",
        template_slug,
    )
    if rows:
        blocks = [f"{r['ws_slug']} / {r['label']}" for r in rows]
        raise HTTPException(
            status_code=409,
            detail={
                "message": f"template utilisé par {len(blocks)} bloc(s)",
                "blocks": blocks,
            },
        )
    # Le dossier de vues part avec le template (T5) : jamais l'un sans l'autre.
    await asyncio.to_thread(delete_template_files, yaml_file, template_slug)
    log.info("template_deleted", template=template_slug)


@router.post(
    "/workspaces/{ws_slug}/templates/import",
    dependencies=[Depends(require_ws_access)],
    response_model=ImportResultOut,
)
async def import_template(
    ws_slug: str,
    body: ImportTemplateIn,
    request: Request,
    _: None = _Auth,
) -> ImportResultOut:
    require_api_key_admin_write(request)
    yaml_file = _find_template_file(body.template)
    pool = request.app.state.pool
    try:
        bundle = load_bundle(yaml_file)  # le template et ses vues de liste (T5)
        report = await run_import(
            pool,
            ws_slug,
            bundle.template,
            dry_run=body.dry_run,
            views=bundle.views,
            list_view_decisions=body.list_view_decisions,
            require_list_view_decisions=body.require_list_view_decisions,
        )
    except TemplateViewError as e:
        raise HTTPException(status_code=422, detail=view_error_detail(e)) from e
    except ListViewDecisionError as e:  # questions sans réponse exigée comprises
        raise HTTPException(status_code=422, detail=decision_error_detail(e)) from e
    except VersionConflictError as e:
        raise HTTPException(status_code=409, detail=str(e)) from e
    except ConcurrentImportError as e:
        raise HTTPException(status_code=409, detail=str(e)) from e
    except ImportConflictError as e:
        conflicts = [{"path": i.path, "detail": i.detail} for i in e.diff.conflicts]
        raise HTTPException(
            status_code=422,
            detail={"message": "conflits bloquants", "conflicts": conflicts},
        ) from e
    except InheritanceCycleError as e:
        raise HTTPException(status_code=422, detail=str(e)) from e
    except MissingTemplateDependencyError as e:
        # 422 et non 404 : le template demandé existe, c'est le workspace qui
        # n'est pas prêt à le recevoir — et le message nomme ce qu'il faut faire.
        raise HTTPException(status_code=422, detail=str(e)) from e
    except UnresolvedTargetTypeError as e:
        raise HTTPException(status_code=422, detail=str(e)) from e
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e
    return ImportResultOut(
        applied=report.applied,
        no_op=report.no_op,
        adds=len(report.diff.adds),
        soft_updates=len(report.diff.soft_updates),
        list_view_plan=plan_out(report.list_view_plan),
    )


@router.get(
    "/workspaces/{ws_slug}/templates",
    dependencies=[Depends(require_ws_access)],
    response_model=list[WorkspaceTemplateOut],
)
async def list_workspace_templates(
    ws_slug: str, request: Request, _: None = _Auth
) -> list[WorkspaceTemplateOut]:
    """Templates globaux dont ce workspace est issu, avec la version importée.

    Le front compare cette version à celle du template global courant
    (`GET /templates`) : si le global est plus récent, il propose une mise à
    jour (additive — cf. la réconciliation de `run_import`, jamais de suppression).
    """
    rows = await request.app.state.pool.fetch(
        "SELECT wti.template, wti.version, wti.imported_at "
        "FROM workspace_template_import wti "
        "JOIN workspace w ON w.workspace_technical_key = wti.workspace_technical_key "
        "WHERE w.slug = $1 ORDER BY wti.template",
        ws_slug,
    )
    return [WorkspaceTemplateOut(**dict(r)) for r in rows]
