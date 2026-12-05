"""Chargement YAML d'un content schema (F11 — le schéma devient de la donnée).

Un content schema est écrit en YAML (plus lisible qu'un JSON brut pour un
humain qui l'édite) mais EST un JSON Schema. On le charge donc en structure
Python ordinaire, sans round-trip : contrairement au contenu `table-schema`
(cf. `codecs/table_schema/yaml_io`), un schéma n'est pas canonicalisé octet pour
octet — c'est sa forme JSON dérivée qui fait foi en base.

**Refus d'une clé dupliquée** : `allow_duplicate_keys=False`. Sans lui, ruamel
garderait silencieusement la dernière occurrence, et un schéma écrit avec deux
`type:` serait admis en gardant un seul — un piège signalé par le cadrage.
"""

from __future__ import annotations

from typing import Any

from ruamel.yaml import YAML
from ruamel.yaml.constructor import DuplicateKeyError
from ruamel.yaml.error import YAMLError


def load_yaml_schema(source: str) -> dict[str, Any]:
    """Source YAML → dict. Lève `ValueError` si illisible ou clé dupliquée.

    La racine d'un content schema est toujours un objet (un JSON Schema est un
    objet) : une racine d'un autre type est refusée plutôt que portée plus loin.
    """
    yaml = YAML(typ="safe")
    yaml.allow_duplicate_keys = False
    try:
        loaded = yaml.load(source)
    except DuplicateKeyError as exc:
        raise ValueError(f"clé dupliquée dans le schéma : {exc}") from exc
    except YAMLError as exc:
        raise ValueError(f"schéma YAML illisible : {exc}") from exc
    if not isinstance(loaded, dict):
        raise ValueError("la racine d'un content schema doit être un objet YAML.")
    return loaded
