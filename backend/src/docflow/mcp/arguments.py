"""Refus d'un argument qu'un outil MCP ne déclare pas.

Les handlers lisent leurs arguments un par un : une clé qu'aucun ne lit était
avalée sans trace. Un filtre mal nommé rendait donc un résultat NON filtré,
d'apparence correcte, sur lequel l'appelant agissait.

Une seule garde, posée au point d'entrée et fondée sur l'`inputSchema` publié :
un outil ajouté demain est couvert sans que personne ait à y penser, ce qu'une
vérification par handler n'aurait pas garanti. `additionalProperties: false` au
schéma a été écarté : le SDK refuserait lui-même l'appel, avec un message en
texte libre, hors de la forme `{error, error_code}` promise aux clients.
"""

from __future__ import annotations

from collections.abc import Mapping

from mcp.types import Tool

from docflow.mcp import errors


def unknown_argument_error(tool: Tool, arguments: Mapping[str, object]) -> dict[str, object] | None:
    """Erreur nommant les arguments non déclarés par `tool`, ou None.

    Ne cite que des NOMS : la valeur reçue peut être du contenu utilisateur.
    """
    accepted = list(tool.inputSchema.get("properties") or {})
    unknown = sorted(set(arguments) - set(accepted))
    if not unknown:
        return None
    return errors.err(
        errors.INVALID,
        f"outil {tool.name} : paramètre inconnu : {', '.join(unknown)} ; "
        f"acceptés : {', '.join(accepted) or '(aucun)'}",
        unknown=unknown,
        accepted=accepted,
    )
