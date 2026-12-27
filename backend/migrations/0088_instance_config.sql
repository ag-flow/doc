-- =====================================================================
-- 0088_instance_config.sql — réglages de l'instance posés depuis l'admin
--
-- Table singleton (une seule ligne, id = true), sur le modèle de
-- events_producer_config : ce qu'un superadmin règle SANS éditer le .env ni
-- redémarrer. Un réglage = une colonne nullable (NULL = non réglé) ; les
-- suivants s'ajoutent par ADD COLUMN.
--
-- public_base_url = adresse publique de l'instance, sans barre finale. Elle
--       choisit où partent le retour Vault, l'OAuth MCP et les liens signés :
--       posée par le superadmin seul, jamais déduite d'un en-tête de requête.
--       La variable d'environnement PUBLIC_BASE_URL reste prioritaire.
-- Aucun secret ici : ce qui est secret reste dans le .env ou le vault.
-- =====================================================================

CREATE TABLE IF NOT EXISTS instance_config (
    id              boolean     PRIMARY KEY DEFAULT true CHECK (id),  -- singleton
    public_base_url text,
    updated_at      timestamptz NOT NULL DEFAULT now()
);
