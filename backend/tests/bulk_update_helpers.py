"""Outils partagés des tests de la mise à jour groupée des templates.

Bibliothèque de test : `bu-zeta` (socle), `bu-alpha` qui le requiert — nommés pour
que l'ordre alphabétique soit l'inverse de l'ordre des dépendances — et `bu-clash`,
dont la v2 change le type d'une propriété (conflit bloquant). `Env` porte les
gestes : publier une version, créer un workspace, importer, appeler le service.
"""

from __future__ import annotations

import pathlib
import uuid
from dataclasses import dataclass
from typing import Any

import asyncpg
import yaml

from docflow.templates import bulk_update
from docflow.templates.bulk_update_schemas import TemplateUpdateRef, TemplateUpdateResult
from docflow.templates.importer import run_import
from docflow.templates.models import Template

_ZETA = {
    1: [{"slug": "ecran", "label": "Écran"}],
    2: [{"slug": "ecran", "label": "Écran"}, {"slug": "maquette", "label": "Maquette"}],
}
_REF = {"slug": "ecran_ref", "label": "Écran", "type": "reference", "target_type": "ecran"}
# v2 cite `maquette`, que seule la v2 de bu-zeta apporte : sans l'enchaînement,
# l'analyse de bu-alpha échouerait.
_REF2 = {
    "slug": "maquette_ref",
    "label": "Maquette",
    "type": "reference",
    "target_type": "maquette",
}
_ALPHA = {
    1: [{"slug": "feature", "label": "Feature", "properties": [_REF]}],
    2: [{"slug": "feature", "label": "Feature", "properties": [_REF, _REF2]}],
}
_CLASH = {
    v: [
        {
            "slug": "note",
            "label": "Note",
            "properties": [{"slug": "niveau", "label": "Niveau", "type": kind}],
        }
    ]
    for v, kind in ((1, "int"), (2, "text"))
}


def library_template(slug: str, version: int) -> dict[str, Any]:
    types = {"bu-zeta": _ZETA, "bu-alpha": _ALPHA, "bu-clash": _CLASH}[slug][version]
    raw: dict[str, Any] = {
        "version": version,
        "template": slug,
        "label": slug.upper(),
        "functional_types": types,
    }
    if slug == "bu-alpha":
        raw["requires"] = ["bu-zeta"]
    return raw


@dataclass
class Env:
    pool: asyncpg.Pool
    lib: pathlib.Path
    me: uuid.UUID
    other: uuid.UUID

    def publish(self, slug: str, version: int) -> None:
        """Pose cette version du template dans la bibliothèque."""
        text = yaml.safe_dump(library_template(slug, version), allow_unicode=True, sort_keys=False)
        (self.lib / f"{slug}.yaml").write_text(text, encoding="utf-8")

    async def workspace(
        self, slug: str, owner: uuid.UUID | None, *, archived: bool = False
    ) -> None:
        await self.pool.execute(
            "INSERT INTO workspace (slug, label, owner_id, archived_at)"
            " VALUES ($1, $2, $3, CASE WHEN $4 THEN now() END)",
            slug,
            f"WS {slug}",
            owner,
            archived,
        )

    async def install(self, ws: str, slug: str, version: int = 1) -> None:
        await run_import(self.pool, ws, Template.model_validate(library_template(slug, version)))

    async def version(self, ws: str, slug: str) -> int | None:
        v: int | None = await self.pool.fetchval(
            "SELECT i.version FROM workspace_template_import i JOIN workspace w"
            " ON w.workspace_technical_key = i.workspace_technical_key"
            " WHERE w.slug = $1 AND i.template = $2",
            ws,
            slug,
        )
        return v

    async def type_count(self, ws: str) -> int:
        n: int = await self.pool.fetchval(
            "SELECT count(*) FROM functional_type t JOIN workspace w"
            " ON w.workspace_technical_key = t.workspace_technical_key WHERE w.slug = $1",
            ws,
        )
        return n

    async def candidates(self) -> list[tuple[str, str, int, int]]:
        items = await bulk_update.list_candidates(self.pool, self.me, self.lib)
        return [(i.workspace, i.template, i.from_version, i.to_version) for i in items]

    async def preview(self) -> list[TemplateUpdateResult]:
        return await bulk_update.preview(self.pool, self.me, self.lib)

    async def apply(self, refs: list[tuple[str, str, int, int]]) -> list[TemplateUpdateResult]:
        items = [
            TemplateUpdateRef(workspace=w, template=t, from_version=f, to_version=v)
            for w, t, f, v in refs
        ]
        return await bulk_update.apply(self.pool, self.me, self.lib, items)


async def insert_user(pool: asyncpg.Pool, email: str, *, admin: bool = False) -> uuid.UUID:
    """Utilisateur local validé, sans mot de passe utilisable."""
    uid: uuid.UUID = await pool.fetchval(
        "INSERT INTO app_user (email, label, password_hash, is_admin, validated, source)"
        " VALUES ($1, $1, 'x', $2, true, 'local') RETURNING id",
        email,
        admin,
    )
    return uid
