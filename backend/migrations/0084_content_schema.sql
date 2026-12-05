-- F11 — le schéma d'un type de contenu devient de la DONNÉE.
--
-- Un `content_schema` porte un JSON Schema (draft figé 2020-12), écrit en YAML et
-- borné à un sous-ensemble (cf. content_schemas/subset.py), stocké à la fois sous
-- sa forme source (`yaml_source`, éditable) et sous sa forme JSON (`json_schema`,
-- qui fait foi à la validation). Il est RATTACHÉ à un type fonctionnel par
-- `functional_type_ref` ; `content_type` identifie la famille de codec.
--
-- Deux portées :
--   - `functional_type_ref = NULL` : schéma PAR DÉFAUT d'une famille de codec
--     (ex. le schéma `table-schema` de référence), non lié à un type fonctionnel.
--   - `functional_type_ref = <id>` : schéma propre à un type fonctionnel donné.

CREATE TABLE IF NOT EXISTS content_schema (
    id                  uuid        PRIMARY KEY DEFAULT gen_random_uuid(),
    content_type        text        NOT NULL,
    functional_type_ref uuid        REFERENCES functional_type(id) ON DELETE CASCADE,
    yaml_source         text        NOT NULL,
    json_schema         jsonb       NOT NULL,
    draft               text        NOT NULL DEFAULT '2020-12',
    schema_version      int         NOT NULL DEFAULT 1,
    created_at          timestamptz NOT NULL DEFAULT now(),
    UNIQUE (functional_type_ref)
);

-- `UNIQUE (functional_type_ref)` n'empêche PAS plusieurs lignes à ref NULL (NULL
-- n'entre pas en conflit avec NULL en PostgreSQL). Le schéma par défaut d'une
-- famille doit pourtant être unique, sinon `get_schema_for_content_type` devient
-- non déterministe : on l'impose par un index partiel sur `content_type` pour les
-- seules lignes à ref NULL.
CREATE UNIQUE INDEX IF NOT EXISTS content_schema_default_per_type
    ON content_schema (content_type)
    WHERE functional_type_ref IS NULL;
