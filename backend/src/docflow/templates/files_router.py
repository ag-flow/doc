"""Routes REST des fichiers de templates : envoi, téléchargement, source (T5, lot 2).

- `POST /templates/upload` (multipart, champ `file`) : `.yaml` seul ou `.zip` en
  disposition canonique ; création seule, comme `POST /templates`. Réservé aux
  admins, comme toute écriture de la bibliothèque.
- `GET /templates/{slug}/download` : `.zip` si le template cite des vues, `.yaml`
  seul sinon.
- `GET /templates/{slug}/source` : JSON `{template, yaml_content, views}` — la
  lecture des vues, sans toucher au texte brut de `GET /templates/{slug}/yaml`
  que l'interface consomme.

Même bibliothèque que les autres routes REST (`router.library_dir()`). Le travail
sur fichiers (lecture, décompression, écriture) tourne hors de la boucle.
"""

from __future__ import annotations

import asyncio
import re

from fastapi import APIRouter, Depends, File, UploadFile
from fastapi.responses import Response

from docflow.auth.deps import require_authenticated, require_superadmin_write
from docflow.templates import library_ops
from docflow.templates import router as rest
from docflow.templates.library_http import library_errors
from docflow.templates.library_schemas import TemplateSourceOut, TemplateUploadOut, template_info

router = APIRouter(tags=["templates"])

_Auth = Depends(require_authenticated)
# Installer dans la bibliothèque commune : réservé aux admins (ticket 86c3367a).
_Admin = Depends(require_superadmin_write)

_UNSAFE_FILENAME_RE = re.compile(r"[^A-Za-z0-9._-]")


@router.post("/templates/upload", response_model=TemplateUploadOut, status_code=201)
async def upload_template(file: UploadFile = File(...), _: None = _Admin) -> TemplateUploadOut:
    """Installe un template depuis un fichier : `.yaml` (sans vue) ou `.zip`.

    Tout est validé avant d'écrire : YAML, héritage, archive (chemins, liens,
    disposition, tailles), vues citées. Un fichier de `<slug>.views/` que
    `list_views` ne cite pas est ignoré et signalé dans `warnings`."""
    data = await file.read(library_ops.max_upload_bytes() + 1)  # lecture bornée
    with library_errors():
        done = await asyncio.to_thread(
            library_ops.install_upload, rest.library_dir(), file.filename or "", data
        )
    info = template_info(done.template, done.resolved, done.path.name)
    return TemplateUploadOut(**info.model_dump(), warnings=done.warnings)


@router.get("/templates/{template_slug}/download")
async def download_template(template_slug: str, _: None = _Auth) -> Response:
    """Le template tel qu'installé, en fichier : `.zip` s'il cite des vues."""
    with library_errors():
        out = await asyncio.to_thread(library_ops.download, rest.library_dir(), template_slug)
    # Le nom vient du slug du template, que le modèle ne borne pas : on n'en garde
    # que des caractères sûrs dans un en-tête (ni guillemet, ni retour à la ligne).
    filename = _UNSAFE_FILENAME_RE.sub("_", out.filename)
    return Response(
        content=out.content,
        media_type=out.media_type,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/templates/{template_slug}/source", response_model=TemplateSourceOut)
async def get_template_source(template_slug: str, _: None = _Auth) -> TemplateSourceOut:
    """YAML source (héritage non résolu) et vues citées présentes dans la bibliothèque."""
    with library_errors():
        payload = await asyncio.to_thread(library_ops.source, rest.library_dir(), template_slug)
    return TemplateSourceOut(**payload)
