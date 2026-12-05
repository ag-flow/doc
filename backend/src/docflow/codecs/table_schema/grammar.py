"""Vocabulaire et forme canonique du type de contenu `table-schema` (épic MLD — F5).

Base : **Table Schema** (Frictionless). Les ajouts propres à docflow sont isolés
sous le préfixe ``docflow.`` — ainsi une évolution future de la spec ne peut pas
entrer en collision avec nos extensions, et un lecteur voit d'un coup d'œil ce
qui est standard et ce qui ne l'est pas.

Règle structurante : **types LOGIQUES, jamais physiques.** Un modèle décrit ce
qu'une donnée *est* (`string`), pas comment un SGBD la range (`varchar(255)`).
Le choix physique appartient à l'implémentation, pas au modèle.
"""

from __future__ import annotations

from pathlib import Path

from docflow.content_schemas.yaml_io import load_yaml_schema

#: Préfixe des extensions docflow (voir en-tête).
NS = "docflow."

#: Identifiant stable d'un champ / d'une relation.
ID_KEY = f"{NS}id"
#: Relations entre tables — extension docflow (`foreignKeys` de la spec ne
#: porte ni cardinalité ni libellé, et on veut un id stable par relation).
RELATIONS_KEY = f"{NS}relations"

#: Article de grammaire, cité dans chaque erreur pour que l'appelant lise la règle.
#: « 5.8 Grammaire table-schema », bloc Documentation du workspace docflow.
GRAMMAR_DOC = "docflow://doc/e29576c2-eaf7-4cc4-844c-b5db356f9dc7"

# ── Vocabulaire énumérable : DE LA DONNÉE, une seule source (F11 — Task 7) ─────
# Les types logiques et les cardinalités ne sont plus câblés ici : ils sont lus
# dans le content schema `table-schema` de référence (le seed, source unique).
# Le schéma STOCKÉ en base fait foi à la validation (cf. content_validation →
# codec.validate) ; ces constantes n'en sont que le FALLBACK, dérivé du même
# artefact pour qu'il n'existe aucune seconde liste à maintenir.

#: Schéma `table-schema` de référence, à la racine du paquet.
_SEED_SCHEMA_PATH = Path(__file__).parents[2] / "content_schemas" / "seeds" / "table_schema.yaml"


def _seed_enum(entry_key: str, prop: str) -> tuple[str, ...]:
    """Enum de `properties.<entry_key>.items.properties.<prop>` dans le seed."""
    schema = load_yaml_schema(_SEED_SCHEMA_PATH.read_text())
    enum = schema["properties"][entry_key]["items"]["properties"][prop]["enum"]
    return tuple(enum)


#: Types LOGIQUES acceptés (sous-ensemble curaté de Table Schema + `uuid`/`text`).
FIELD_TYPES: tuple[str, ...] = _seed_enum("fields", "type")

#: Cardinalités d'une relation.
CARDINALITIES: tuple[str, ...] = _seed_enum(f"{NS}relations", "cardinality")

#: Types physiques fréquemment écrits par réflexe, et leur équivalent logique.
#: Sert à produire un refus PÉDAGOGIQUE plutôt qu'un simple « type inconnu ».
PHYSICAL_HINTS: dict[str, str] = {
    "varchar": "string",
    "char": "string",
    "nvarchar": "string",
    "longtext": "text",
    "clob": "text",
    "int": "integer",
    "int4": "integer",
    "int8": "integer",
    "bigint": "integer",
    "smallint": "integer",
    "serial": "integer",
    "bigserial": "integer",
    "float": "number",
    "float8": "number",
    "double": "number",
    "decimal": "number",
    "numeric": "number",
    "real": "number",
    "money": "number",
    "bool": "boolean",
    "bit": "boolean",
    "timestamp": "datetime",
    "timestamptz": "datetime",
    "datetime2": "datetime",
    "jsonb": "object",
    "json": "object",
    "blob": "any",
    "bytea": "any",
}

# ── Ordre canonique des clés ──────────────────────────────────────────────────
# La sérialisation réordonne toujours selon ces listes : deux documents de même
# sens produisent le même texte, octet pour octet. C'est ce qui rend les diffs
# lisibles et le versionnement utile.

SCHEMA_KEY_ORDER: tuple[str, ...] = (
    "name",
    "title",
    "description",
    "fields",
    "primaryKey",
    RELATIONS_KEY,
)

FIELD_KEY_ORDER: tuple[str, ...] = (
    ID_KEY,
    "name",
    "title",
    "type",
    "format",
    "description",
    "constraints",
)

RELATION_KEY_ORDER: tuple[str, ...] = (
    ID_KEY,
    "name",
    "title",
    "description",
    "cardinality",
    "from",
    "to",
)

CONSTRAINT_KEY_ORDER: tuple[str, ...] = (
    "required",
    "unique",
    "minimum",
    "maximum",
    "minLength",
    "maxLength",
    "pattern",
    "enum",
)


def order_keys(mapping: dict[str, object], order: tuple[str, ...]) -> dict[str, object]:
    """Réordonne selon `order` ; les clés hors vocabulaire suivent, triées.

    Les clés inconnues ne sont pas jetées : un contenu que docflow ne comprend
    pas entièrement doit survivre à un aller-retour. Les perdre silencieusement
    détruirait du travail utilisateur.
    """
    ordered = {k: mapping[k] for k in order if k in mapping}
    rest = {k: mapping[k] for k in sorted(mapping) if k not in ordered}
    return {**ordered, **rest}
