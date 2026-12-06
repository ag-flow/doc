-- Épic « Vues de liste personnalisées », T1 — rangement des vues À PART.
--
-- Une vue de liste est un DOCUMENT (grammaire `list-view`) rattaché à un bloc,
-- mais elle ne doit JAMAIS compter ni s'afficher parmi les objets du bloc. Le
-- marqueur est une colonne dédiée — et non le `type` de contenu : un document
-- ordinaire pourrait un jour être lui aussi d'un type particulier sans être une
-- vue. Additive, non nullable, défaut false : comme `exposed` (0013), elle
-- s'applique à l'existant sans reprise.

ALTER TABLE document ADD COLUMN IF NOT EXISTS is_list_view boolean NOT NULL DEFAULT false;

-- Sert le listing des vues d'un bloc (petit sous-ensemble) sans scanner tous les
-- documents ; index partiel, donc à coût quasi nul pour les documents ordinaires.
CREATE INDEX IF NOT EXISTS idx_document_list_view
    ON document (data_block_ref)
    WHERE is_list_view;
