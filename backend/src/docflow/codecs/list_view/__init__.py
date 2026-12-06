"""Codec du type de contenu `list-view` (épic « Vues de liste », T1).

Une vue de liste est un document décrivant COMMENT lister les objets d'un bloc :
ses niveaux, ses colonnes par type, ses filtres de tête. Le corps est un YAML à
grammaire contrôlée (cf. `grammar`, `validate`). Ce codec en porte la lecture
(fail-soft) et la validation de structure ; les renvois au workspace sont
validés ailleurs, à l'écriture (`documents.list_view_validation`).
"""

from __future__ import annotations

from typing import Any

from docflow.codecs.base import CodecError, ContentCodec
from docflow.codecs.list_view import grammar
from docflow.codecs.list_view.validate import validate_structure
from docflow.codecs.table_schema import yaml_io

CONTENT_TYPE = "list-view"


class ListViewCodec(ContentCodec[dict[str, Any]]):
    """Codec `list-view`. Le modèle canonique est la vue désérialisée."""

    content_type = CONTENT_TYPE

    def parse(self, content: str | None) -> dict[str, Any]:
        """Contenu → vue. Ne lève jamais : un document abîmé reste lisible."""
        try:
            loaded = yaml_io.load(content)
        except yaml_io.YamlSyntaxError:
            return {}
        return loaded if isinstance(loaded, dict) else {}

    def serialize(self, model: dict[str, Any]) -> str:
        return yaml_io.dump(model) if model else ""

    def to_plain_text(self, content: str | None) -> str:
        """Projection pour la recherche : le nom de la vue, pas sa syntaxe."""
        view = self.parse(content)
        name = view.get("name")
        return name.strip() if isinstance(name, str) else ""

    def validate(
        self, content: str | None, *, stored_schema: dict[str, Any] | None = None
    ) -> list[CodecError]:
        """Erreurs de STRUCTURE empêchant d'accepter cette vue.

        Les renvois croisés au workspace (types/propriétés cités) sont validés à
        la frontière d'écriture, qui a la connexion ; ici, forme seulement.
        """
        try:
            loaded = yaml_io.load(content)
        except yaml_io.YamlSyntaxError as exc:
            return [
                CodecError(
                    path="",
                    message=f"YAML illisible : {exc.detail}",
                    code="content_unparseable",
                    doc=grammar.GRAMMAR_DOC,
                )
            ]
        return validate_structure(loaded)
