-- F11 — seed du schéma `table-schema` de référence (artefact de design, Task 1).
--
-- Le schéma MLD par défaut de la famille `table-schema` : `functional_type_ref`
-- NULL (non lié à un type fonctionnel précis). `yaml_source` est la source
-- éditable VERBATIM ; `json_schema` en est la forme JSON dérivée, qui fait foi à
-- la validation d'instance. ON CONFLICT DO NOTHING : rejouer la migration (ou la
-- jouer sur une base qui porte déjà un défaut `table-schema`) est un no-op.

INSERT INTO content_schema (content_type, functional_type_ref, yaml_source, json_schema, draft)
VALUES (
    'table-schema',
    NULL,
    $yaml$# Schéma de contenu du type `table-schema` (F11 — le schéma devient de la donnée).
#
# JSON Schema draft 2020-12, écrit dans le SOUS-ENSEMBLE admissible (cf.
# content_schemas/subset.py) : objets, champs typés, `array` d'objets au premier
# rang, `enum`, `required`, `$ref`/`$defs`. Aucun `oneOf`/`anyOf`/`allOf`/`if`.
#
# Ce fichier est l'ARTEFACT DE DESIGN de F11 : il prouve que la part énumérable
# de la grammaire `table-schema` (les 13 types logiques, les 4 cardinalités)
# rentre dans le sous-ensemble sans l'élargir.
#
# Ce qui N'Y EST PAS, et pourquoi :
#   - L'extrémité `to` d'une relation est `{resource, fields}` : un objet
#     imbriqué dans le tableau d'objets `docflow.relations` formerait un 2e
#     niveau d'imbrication, interdit par le sous-ensemble (≤ 1). Les extrémités
#     `from`/`to` et la cohérence des renvois restent donc validées
#     applicativement par codecs/table_schema/validate.py (règles non
#     exprimables en JSON Schema : regex de nom, renvoi de champ, type physique).
#   - `name` : la contrainte « lettre puis [A-Za-z0-9_], ≤ 63 » est un `pattern`,
#     hors liste blanche du sous-ensemble ; `name` reste typé `string` ici et sa
#     forme est vérifiée par validate.py.
$schema: https://json-schema.org/draft/2020-12/schema
type: object
title: table-schema
description: Schéma d'une table — ses champs et ses relations vers d'autres tables.
required:
  - name
  - fields
properties:
  name:
    type: string
    description: Identifiant sobre de la table.
  title:
    type: string
  description:
    type: string
  fields:
    type: array
    description: Les champs de la table.
    items:
      type: object
      required:
        - name
        - type
      properties:
        docflow.id:
          type: string
          description: Identifiant stable alloué par docflow (fld_…).
        name:
          type: string
        title:
          type: string
        description:
          type: string
        type:
          type: string
          description: Type LOGIQUE du champ.
          enum:
            - string
            - text
            - integer
            - number
            - boolean
            - date
            - time
            - datetime
            - duration
            - uuid
            - object
            - array
            - any
        primary_key:
          type: boolean
          description: Le champ fait-il partie de la clé primaire.
  docflow.relations:
    type: array
    description: Relations vers d'autres tables (extension docflow).
    items:
      type: object
      required:
        - name
        - cardinality
      properties:
        docflow.id:
          type: string
          description: Identifiant stable alloué par docflow (rel_…).
        name:
          type: string
        title:
          type: string
        description:
          type: string
        cardinality:
          type: string
          enum:
            - one-to-one
            - one-to-many
            - many-to-one
            - many-to-many
$yaml$,
    $json${
  "$schema": "https://json-schema.org/draft/2020-12/schema",
  "type": "object",
  "title": "table-schema",
  "description": "Schéma d'une table — ses champs et ses relations vers d'autres tables.",
  "required": [
    "name",
    "fields"
  ],
  "properties": {
    "name": {
      "type": "string",
      "description": "Identifiant sobre de la table."
    },
    "title": {
      "type": "string"
    },
    "description": {
      "type": "string"
    },
    "fields": {
      "type": "array",
      "description": "Les champs de la table.",
      "items": {
        "type": "object",
        "required": [
          "name",
          "type"
        ],
        "properties": {
          "docflow.id": {
            "type": "string",
            "description": "Identifiant stable alloué par docflow (fld_…)."
          },
          "name": {
            "type": "string"
          },
          "title": {
            "type": "string"
          },
          "description": {
            "type": "string"
          },
          "type": {
            "type": "string",
            "description": "Type LOGIQUE du champ.",
            "enum": [
              "string",
              "text",
              "integer",
              "number",
              "boolean",
              "date",
              "time",
              "datetime",
              "duration",
              "uuid",
              "object",
              "array",
              "any"
            ]
          },
          "primary_key": {
            "type": "boolean",
            "description": "Le champ fait-il partie de la clé primaire."
          }
        }
      }
    },
    "docflow.relations": {
      "type": "array",
      "description": "Relations vers d'autres tables (extension docflow).",
      "items": {
        "type": "object",
        "required": [
          "name",
          "cardinality"
        ],
        "properties": {
          "docflow.id": {
            "type": "string",
            "description": "Identifiant stable alloué par docflow (rel_…)."
          },
          "name": {
            "type": "string"
          },
          "title": {
            "type": "string"
          },
          "description": {
            "type": "string"
          },
          "cardinality": {
            "type": "string",
            "enum": [
              "one-to-one",
              "one-to-many",
              "many-to-one",
              "many-to-many"
            ]
          }
        }
      }
    }
  }
}$json$::jsonb,
    '2020-12'
)
ON CONFLICT (content_type) WHERE functional_type_ref IS NULL DO NOTHING;
