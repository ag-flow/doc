-- Ticket T5 — un template dépose des vues de liste dans les blocs de ses types.
--
-- Deux tables, purement additives.
--
-- I3 — `workspace_template_list_view` : copie, au workspace, des vues de la
-- version importée d'un template. Réécrite à chaque import appliqué (no_op
-- compris). La création d'un bloc y lit les vues à déposer : jamais le disque,
-- dont le contenu a pu changer depuis l'import.
--
-- I4 — `template_list_view_deposit` : trace de ce qu'un template a déposé dans un
-- bloc. Ancrée sur l'UUID du document de vue (son slug reste libre de changer) ;
-- `view_slug` est l'identité côté template. Supprimer la vue met `document_ref` à
-- NULL (la trace dit alors « supprimée ») ; supprimer le bloc emporte la trace.
-- `deposited_hash` = empreinte de la vue du template au dernier dépôt, écrasement
-- ou remise : c'est elle qui distingue « modifiée dans le bloc » de « changée
-- dans le template ».

CREATE TABLE IF NOT EXISTS workspace_template_list_view (
    workspace_technical_key uuid        NOT NULL
        REFERENCES workspace(workspace_technical_key) ON DELETE CASCADE,
    template                text        NOT NULL,
    view_slug               text        NOT NULL,
    position                integer     NOT NULL,
    content                 text        NOT NULL,
    content_hash            text        NOT NULL,
    imported_at             timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (workspace_technical_key, template, view_slug)
);

CREATE TABLE IF NOT EXISTS template_list_view_deposit (
    id                      uuid        PRIMARY KEY DEFAULT gen_random_uuid(),
    workspace_technical_key uuid        NOT NULL
        REFERENCES workspace(workspace_technical_key) ON DELETE CASCADE,
    data_block_ref          uuid        NOT NULL REFERENCES data_block(id) ON DELETE CASCADE,
    template                text        NOT NULL,
    view_slug               text        NOT NULL,
    document_ref            uuid        REFERENCES document(doc_technical_key) ON DELETE SET NULL,
    deposited_hash          text        NOT NULL,
    created_at              timestamptz NOT NULL DEFAULT now(),
    updated_at              timestamptz NOT NULL DEFAULT now(),
    -- Une trace par (bloc, template, vue) : c'est la clé de la réconciliation.
    UNIQUE (data_block_ref, template, view_slug)
);

-- Un document de vue n'est porté que par une seule trace : deux traces sur le
-- même document se disputeraient son écrasement.
CREATE UNIQUE INDEX IF NOT EXISTS template_list_view_deposit_document_uix
    ON template_list_view_deposit (document_ref)
    WHERE document_ref IS NOT NULL;
