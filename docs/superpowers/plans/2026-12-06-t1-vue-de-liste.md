# T1 — Définir une vue de liste (document rattaché au bloc) — Plan d'implémentation

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Poser l'objet « vue de liste » : un document à grammaire contrôlée (`content_type` = `list-view`), rattaché à un bloc mais rangé à part (invisible des objets), créable/listable par l'interface et par MCP, validé à l'écriture contre les types et propriétés réels du workspace. Aucun affichage de la vue (c'est T2).

**Architecture :** Une vue est un **document** (`document.type = 'list-view'`, `functional_type_ref = NULL`, `parent = NULL`, `data_block_ref` = le bloc) marqué par une **colonne dédiée `document.is_list_view`** (additive, `NOT NULL DEFAULT false`, dans le style de `exposed`). Cette colonne — et non le `content_type` — est le marqueur d'exclusion : on ajoute `AND NOT d.is_list_view` à tous les points de listage et de comptage d'objets d'un bloc. La **grammaire** de la vue est un YAML validé par un **codec `list-view`** (structure, façon `table-schema`) ; les **renvois croisés** au workspace (types/propriétés cités existent et conviennent) sont validés à la frontière d'écriture, avec la connexion (même patron async que `content_validation.ensure_valid`, F11). On ne touche PAS à la feature `saved_view`/`views/` existante (décision Gael 2026-12-06 : coexistence, nom distinct).

**Tech Stack :** Python 3.12, FastAPI, asyncpg, ruamel.yaml (déjà présent). Front : Vite/React/TS strict, TanStack Query, Vitest. **Aucune dépendance nouvelle.**

**Spec :** docflow `docflow`, bloc `backlog`, épic « Vues de liste personnalisées » `954c6539-1f08-4aee-a312-232c05886b41` (décisions D1–D18) et ticket T1 `40185529-8229-461a-9310-d9d2b6a49e55` (lus intégralement). Cartographie du code faite le 2026-12-06.

## Global Constraints

- **Neutralité** : aucun slug de type, de propriété ou de valeur écrit en dur dans le code. La grammaire ne manipule que des slugs du workspace (D1 « principe à ne pas trahir », T1 « règle de neutralité »).
- **Une vue = un document, jamais ailleurs** (D1, D13) : stockage interdit hors d'un document ; pas d'écran de formulaire ; création/édition par l'éditeur **et** par MCP.
- **Pas de type fonctionnel « vue »** dans le modèle de l'utilisateur (D15). Le marqueur est technique (`is_list_view`), le type de contenu est `list-view`.
- Un document de vue **n'apparaît jamais** dans la liste des objets, ni dans les comptages, ni dans `query_documents` / `list_block_tree` / `list_block_objects` / `list_block_documents` (critères T1).
- **Filtrage côté serveur uniquement** (épic « Filtrer sans perdre l'arborescence » `2ae070a4`) : jamais de filtrage client par-dessus une liste paginée.
- Migrations immuables, numérotées à partir de **`0086`**, idempotentes (DDL `IF NOT EXISTS` / `ADD COLUMN IF NOT EXISTS`), appliquées sur base vierge ET existante.
- Droits : ceux des documents du bloc — qui ne peut pas écrire dans le bloc ne peut pas créer/modifier une vue.
- Validation à l'écriture sur **toutes les voies** (interface, API REST, MCP).

## Review Focus

- **Vue sans niveau 1** → refus avec message actionnable → pinné en Task 2.
- **`IN` citant un type inconnu du workspace, ou colonne/filtre citant une propriété absente du type visé** → refus → pinné en Task 3.
- **Filtre `tags` sur une propriété qui n'est pas une `restricted_list` à valeurs** → refus → pinné en Task 3.
- **Un document de vue fuit dans un listage/comptage d'objets** (le trou le plus probable : un des ~6 sites oublié) → pinné en Task 4 (un test par site de lecture).
- **Collision de nommage avec `saved_view`** : le nouvel objet s'appelle « vue de liste » / `list-view`, endpoints `/blocks/{block}/list-views`, API front `listViewsApi` — jamais `viewsApi` → pinné en Task 5 et Task 7 (assertions de chemin).

---

### Task 1 : Grammaire + codec `list-view` (structure seule), enregistré au registre

**Files:**
- Create: `backend/src/docflow/codecs/list_view/__init__.py` (codec)
- Create: `backend/src/docflow/codecs/list_view/grammar.py` (noms de champs, regex de slug, valeurs d'affichage admises)
- Create: `backend/src/docflow/codecs/list_view/validate.py` (`validate_structure`)
- Modify: `backend/src/docflow/documents/content_types.py:12` (ajouter l'entrée `list-view`)
- Modify: `backend/src/docflow/codecs/__init__.py:42` (ajouter au `REGISTRY`)
- Test: `backend/tests/test_codec_list_view.py`

**Interfaces:**
- Consumes : `CodecError`, `ContentCodec` (`codecs/base.py`) ; `yaml_io.load` / `YamlSyntaxError` (réutiliser `codecs.table_schema.yaml_io`).
- Produces : `ListViewCodec(ContentCodec[dict])` avec `content_type = "list-view"` ; `validate_structure(view: Any) -> list[CodecError]` (grammaire, SANS accès workspace). Codes : `empty_content`, `invalid_root`, `missing_name`, `missing_levels`, `invalid_levels`, `invalid_level`, `invalid_in`, `invalid_columns`, `invalid_filter`, `unknown_filter_display` (avec `allowed=("tags",)`). `parse`/`to_plain_text` fail-soft ; `canonicalize`/`references` = défauts de base.

Grammaire (YAML) fixée par ce plan :
```yaml
name: <chaîne non vide>
levels:                 # array, >= 1
  - in: [slugType, ...] # optionnel ; array de slugs ; absent = tout
columns:                # map slugType -> [slugProp, ...]
  slugType: [slugProp, ...]
filters:                # array, optionnel
  - property: slugProp
    type: slugType
    display: tags        # seule valeur admise
```

- [ ] **Step 1 : Écrire `grammar.py`** — `DISPLAY_TAGS = "tags"`, `FILTER_DISPLAYS = ("tags",)`, `SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9_-]*$")`, `GRAMMAR_DOC` (pointeur article, rempli en Task 7 ; constante `str`).
- [ ] **Step 2 : Écrire le test** `test_codec_list_view.py` (structure uniquement) :
```python
def test_vue_minimale_valide():
    assert validate_structure({"name": "V", "levels": [{"in": ["feature"]}]}) == []
def test_sans_niveau_est_refuse():
    assert any(e.code == "missing_levels" for e in validate_structure({"name": "V"}))
    assert any(e.code == "invalid_levels" for e in validate_structure({"name": "V", "levels": []}))
def test_nom_obligatoire():
    assert any(e.code == "missing_name" for e in validate_structure({"levels": [{}]}))
def test_display_inconnu_liste_les_valeurs():
    errs = validate_structure({"name":"V","levels":[{}],"filters":[{"property":"p","type":"t","display":"radio"}]})
    assert any(e.code == "unknown_filter_display" and "tags" in e.allowed for e in errs)
def test_in_doit_etre_une_liste_de_slugs():
    assert any(e.code == "invalid_in" for e in validate_structure({"name":"V","levels":[{"in":"feature"}]}))
def test_le_codec_est_servi_par_le_registre():
    from docflow.codecs import codec_for
    assert isinstance(codec_for("list-view"), ListViewCodec)
def test_yaml_casse_donne_content_unparseable():
    assert CODEC.validate("name: v\n  bad: [")[0].code == "content_unparseable"
```
- [ ] **Step 3 : Run** `uv run --no-sync pytest tests/test_codec_list_view.py -v` — Expected: FAIL (modules absents).
- [ ] **Step 4 : Implémenter** `validate_structure` (collecte toutes les erreurs en une passe, façon `table_schema/validate.py`), le `ListViewCodec`, l'entrée `content_types.CONTENT_TYPES["list-view"]` et l'ajout au `REGISTRY`.
- [ ] **Step 5 : Run** — Expected: PASS. **Step 6 : Commit** `feat(codecs): codec list-view — grammaire et validation de structure`.

---

### Task 2 : Validation des renvois croisés au workspace (async)

**Files:**
- Create: `backend/src/docflow/documents/list_view_validation.py`
- Test: `backend/tests/test_list_view_validation.py`

**Interfaces:**
- Consumes : `CodecError`, `validate_structure` (Task 1), `yaml_io.load`. Lit les types fonctionnels du workspace et leurs propriétés via `types.service.list_types_rich(pool, ws_slug)` (retourne, par type, `slug` + `properties[]` avec `slug`, `type`, `allowed_values[]`).
- Produces : `async def ensure_list_view_valid(conn, ws_slug: str, content: str | None) -> None` — lève `HTTPException(422)` (même forme `{code, message, issues:[{path,code,message,allowed?}]}` que `content_validation.ensure_valid`) si la vue est invalide. Enchaîne : parse YAML (→ `content_unparseable`), `validate_structure` (grammaire), puis renvois croisés. Codes croisés : `unknown_type` (type cité absent du workspace, `allowed` = types connus), `unknown_property` (propriété absente du type visé, `allowed` = props du type), `property_not_restricted` (filtre `tags` sur une propriété non `restricted_list` ou sans valeur).

- [ ] **Step 1 : Écrire le test** (DB réelle, fixtures `test_block` qui fournit un workspace + un type `root-type`) — ajouter au type `root-type` une propriété `restricted_list` avec valeurs et une propriété `text`, via les helpers existants ; puis :
```python
async def test_vue_valide_passe(db_pool, test_block): ...            # IN root-type, colonne=prop text, filtre tags sur la restricted_list → aucune exception
async def test_in_type_inconnu_refuse(db_pool, test_block):          # IN [n-existe-pas] → 422 unknown_type
async def test_colonne_propriete_absente_refuse(db_pool, test_block):# columns: {root-type: [prop_absente]} → 422 unknown_property
async def test_filtre_tags_sur_propriete_non_restricted_refuse(...): # filtre tags sur la prop text → 422 property_not_restricted
async def test_filtre_tags_sur_restricted_sans_valeur_refuse(...):   # restricted_list sans allowed_value → 422 property_not_restricted
```
- [ ] **Step 2 : Run** — Expected: FAIL (module absent).
- [ ] **Step 3 : Implémenter** `ensure_list_view_valid`. Construire une fois la table `{type_slug: {prop_slug: prop_def}}` depuis `list_types_rich`. Vérifier chaque slug de `levels[].in`, chaque clé de `columns` et chaque `filters[].type` ∈ types connus ; chaque prop de `columns[type]` et chaque `filters[].property` ∈ props du type ; pour un filtre, la prop doit être `restricted_list` avec `allowed_values` non vide.
- [ ] **Step 4 : Run** — Expected: PASS. **Step 5 : Commit** `feat(documents): validation des renvois d'une vue de liste au workspace`.

---

### Task 3 : Colonne `is_list_view` + exclusion à tous les points de listage/comptage

**Files:**
- Create: `backend/migrations/0086_document_is_list_view.sql`
- Modify: `backend/src/docflow/blocks/service.py:33` (`documents_count`), `:400` (`_COUNT_BLOCK_DEPENDENTS`), `:123`+ (`list_present_type_slugs`/`list_present_content_types`)
- Modify: `backend/src/docflow/documents/block_query.py:395` (WHERE `query_documents`), `:131`/`:154` (`list_block_objects` docs + total)
- Modify: `backend/src/docflow/documents/block_tree.py:44` (`_tree_sql` racines + total)
- Modify: `backend/src/docflow/documents/block_ops.py:21` (`_SELECT_BLOCK_HEAD`)
- Test: `backend/tests/test_list_view_hidden.py`

**Interfaces:**
- Produces : colonne `document.is_list_view boolean NOT NULL DEFAULT false`. Tous les listages/comptages d'OBJETS d'un bloc portent `AND NOT d.is_list_view` (ou `AND d.is_list_view = false`). Aucune nouvelle fonction publique : l'exclusion est interne aux requêtes existantes.

- [ ] **Step 1 : Écrire `0086_document_is_list_view.sql`** — `ALTER TABLE document ADD COLUMN IF NOT EXISTS is_list_view boolean NOT NULL DEFAULT false;` + index partiel `CREATE INDEX IF NOT EXISTS idx_document_list_view ON document (data_block_ref) WHERE is_list_view;` (sert le listing des vues, Task 4).
- [ ] **Step 2 : Écrire le test** `test_list_view_hidden.py` : insérer directement (SQL) deux documents dans un bloc — un objet ordinaire, un `is_list_view=true` — puis asserter, pour CHAQUE site de lecture, que seul l'objet ordinaire est vu :
```python
async def test_documents_count_exclut_les_vues(db_pool, test_block): ...   # blocks.service documents_count == 1
async def test_query_documents_exclut_les_vues(...): ...                   # block_query.query_documents
async def test_list_block_tree_exclut_les_vues(...): ...                   # block_tree.list_block_tree (total ET roots)
async def test_list_block_objects_exclut_les_vues(...): ...                # block_query.list_block_objects (total ET objects)
async def test_list_block_documents_exclut_les_vues(...): ...              # block_ops.list_block_documents
async def test_facettes_excluent_les_vues(...): ...                        # list_present_type_slugs / list_present_content_types
async def test_suppression_bloc_compte_sans_les_vues(...): ...             # _COUNT_BLOCK_DEPENDENTS : le décompte n'inclut pas la vue
```
- [ ] **Step 3 : Run** `uv run --no-sync python -m docflow.db.apply` sur base vierge puis existante (no-op au rejeu) ; puis le test — Expected: FAIL (colonne absente puis exclusions manquantes).
- [ ] **Step 4 : Implémenter** la migration et ajouter `AND NOT d.is_list_view` à chaque requête listée (vérifier l'alias réel `d`/`doc` de chaque requête). 
- [ ] **Step 5 : Run** — Expected: PASS, et `uv run --no-sync pytest -q` sur les fichiers de listage existants (`test_block_query*.py`, `test_blocks.py`, `test_block_tree*.py`) sans régression. **Step 6 : Commit** `feat(documents): colonne is_list_view et exclusion des vues de tout listage d'objets`.

---

### Task 4 : Service + endpoints REST « vues de liste » d'un bloc

**Files:**
- Create: `backend/src/docflow/list_views/__init__.py`, `backend/src/docflow/list_views/service.py`, `backend/src/docflow/list_views/router.py`
- Modify: `backend/src/docflow/app.py` (import + `include_router`, préfixe `_API`)
- Test: `backend/tests/test_list_views_api.py`

**Interfaces:**
- Consumes : `ensure_list_view_valid` (Task 2) ; insertion de document + version via les primitives existantes (`insert_document_version`), en posant `type='list-view'`, `functional_type_ref=NULL`, `parent=NULL`, `is_list_view=true`, `data_block_ref=<bloc>`. Accès/portée via `require_ws_access` + `require_authenticated` (comme `types/router.py`). Résolution bloc→workspace comme les autres routers de bloc.
- Produces : 
  - `GET /api/workspaces/{ws}/blocks/{block}/list-views` → `list[ListViewOut]` (`{id, title, slug, updated_at}`) — lecture authentifiée.
  - `POST /api/workspaces/{ws}/blocks/{block}/list-views` (corps `{title, slug?, content}`) → `ListViewOut` — écriture ; `ensure_list_view_valid` avant écriture (422) ; slug unique par bloc (409).
  - Service : `async def list_block_views(pool, ws, block) -> list[...]` (WHERE `data_block_ref = $1 AND is_list_view`), `async def create_block_view(pool, ws, block, body, author) -> ...`.

- [ ] **Step 1 : Écrire le test** `test_list_views_api.py` (fixture `client` façon `test_artifact_types.py`, + `test_block`) :
```python
def test_creer_une_vue_puis_la_lister(...):      # POST 201 → GET contient la vue
def test_vue_invalide_refusee_422(...):          # content IN type inconnu → 422
def test_vue_napparait_pas_dans_les_objets(...): # après POST vue, GET .../blocks/{b}/tree ne la montre pas, documents_count inchangé
def test_slug_duplique_409(...):
def test_bloc_sans_vue_liste_vide(...):
def test_droit_ecriture_requis(...):             # user sans droit d'écriture sur le bloc → 403 au POST
def test_supprimer_une_vue(...):                 # DELETE /workspaces/{ws}/documents/{viewId} (suppression document existante) → la vue quitte la liste, les autres restent
def test_vues_independantes_par_bloc(...):       # une vue créée dans le bloc A n'apparaît pas dans la liste du bloc B
def test_supprimer_le_bloc_supprime_ses_vues(...): # cascade data_block_ref ON DELETE CASCADE (vue = document) ; aucune ligne orpheline
```

La **suppression** d'une vue réutilise la suppression de document existante (une vue EST un document) : pas de nouvel endpoint. La **cascade** à la suppression du bloc est celle de `document.data_block_ref ON DELETE CASCADE`, déjà en place.
- [ ] **Step 2 : Run** — FAIL. **Step 3 : Implémenter** service + router + enregistrement dans `app.py`. **Step 4 : Run** — PASS. **Step 5 : Commit** `feat(list-views): service et API REST des vues de liste d'un bloc`.

> **Note interface-contracts :** Task 4 ajoute des routes publiques. Charger la skill `interface-contracts` ; l'article de contrat + l'entrée OpenAPI sont produits en Task 7.

---

### Task 5 : Surface MCP — créer et lister les vues (lire/modifier/supprimer via les outils document existants)

**Files:**
- Modify: `backend/src/docflow/mcp/server.py` (déclaration `_TOOLS`, portée `_WS_TOOLS`, dispatch + handlers)
- Test: `backend/tests/test_mcp_list_views.py`

**Interfaces:**
- Consumes : `list_views.service` (Task 4). Les outils existants `get_document`/`update_document`/`delete_document` servent déjà lire/modifier/supprimer une vue par son id (une vue EST un document) — `update_document` passe par `ensure_valid` + (ajouté en Task 6) la validation croisée, donc une modification MCP est validée comme une création.
- Produces : deux outils MCP :
  - `create_list_view` (écriture) : `{workspace_slug, block_slug, title, slug?, content}` → crée la vue (même service que le POST REST).
  - `list_block_views` (lecture) : `{workspace_slug, block_slug}` → liste les vues du bloc.
  Branchés aux trois endroits : entrée `_TOOLS`, entrée `_WS_TOOLS` (`create_list_view`→écriture, `list_block_views`→lecture), bloc `if name ==` + handler.

- [ ] **Step 1 : Écrire le test** `test_mcp_list_views.py` (appel des handlers via le chemin MCP, façon `test_mcp.py`) :
```python
async def test_mcp_cree_et_liste_une_vue(...):           # create_list_view puis list_block_views la retrouve
async def test_mcp_vue_absente_des_outils_objets(...):   # list_block_tree / query_documents MCP ne montrent pas la vue
async def test_mcp_create_list_view_valide(...):         # content invalide → isError structuré
```
- [ ] **Step 2 : Run** — FAIL. **Step 3 : Implémenter** les deux outils + handlers. **Step 4 : Run** — PASS. **Step 5 : Commit** `feat(mcp): outils create_list_view et list_block_views`.

---

### Task 6 : Brancher la validation croisée sur les écritures génériques (create/update document)

**Files:**
- Modify: `backend/src/docflow/documents/service.py:471` (create), `:619` et `:807` (update)
- Modify: `backend/src/docflow/documents/block_ops.py:375` (create en bloc)
- Test: étendre `backend/tests/test_list_view_validation.py` d'un cas via `update_document`

**Interfaces:**
- Consumes : `ensure_list_view_valid` (Task 2). Produces : à chaque site d'écriture, juste après `ensure_valid(...)`, si le `content_type` effectif est `list-view`, appeler `await ensure_list_view_valid(conn, ws_slug, new_content)`. Ainsi une vue éditée par `update_document` (interface ou MCP) est validée comme à la création. Note : la **création** de vues passe par le service dédié (Task 4) qui valide déjà ; ce branchement couvre les **mises à jour** et toute écriture de contenu `list-view` par les voies génériques.

- [ ] **Step 1 : Écrire le test** : créer une vue (service Task 4), puis `update_document` avec un contenu citant un type inconnu → 422 `unknown_type` ; un update valide → OK.
- [ ] **Step 2 : Run** — FAIL. **Step 3 : Implémenter** le branchement aux 4 sites (le `content_type` d'un update se lit via `codec_for_document`/le `type` du doc). **Step 4 : Run** le test + `uv run --no-sync pytest tests/test_documents*.py tests/test_blocks.py -q` sans régression. **Step 5 : Commit** `feat(documents): les écritures génériques valident le contenu list-view contre le workspace`.

---

### Task 7 : Frontend — espace « Vues de liste » du bloc (créer + lister) et article de grammaire

**Files:**
- Modify: `frontend/src/lib/api.ts` (ajouter `ListViewOut` + `listViewsApi` : `list`, `create`)
- Modify: `frontend/src/pages/BlockDocumentList.tsx` (point d'entrée « Vues de liste » — distinct du bloc « vues enregistrées » `saved_view` existant — listant les vues et ouvrant/créant un document de vue dans l'éditeur)
- Create: `frontend/src/test/listViews.test.tsx`
- Doc : article docflow bloc `documentation` « 5.x — Grammaire d'une vue de liste (pour agents) » + entrée OpenAPI des routes (contrat)

**Interfaces:**
- Consumes : `listViewsApi.list(ws, block)` / `listViewsApi.create(ws, block, body)` (Task 4) via TanStack Query. Produces : un panneau listant les vues du bloc avec une action « nouvelle vue » qui crée un document `list-view` et l'ouvre dans l'éditeur de document existant. Aucun affichage de la vue elle-même (T2). `listViewsApi` ne réutilise JAMAIS `viewsApi` (collision `saved_view`).

- [ ] **Step 1 : Écrire le test** (Vitest, `../lib/api` mocké façon `ArtifactTypesAdmin.test.tsx`) : le panneau liste les vues renvoyées par `listViewsApi.list` ; l'action « nouvelle vue » appelle `listViewsApi.create` sur `/blocks/{block}/list-views` (assertion de chemin, pas `viewsApi`). **Step 2 : Run** `npm run test -- --run src/test/listViews.test.tsx` — FAIL. **Step 3 : Implémenter** `listViewsApi` + le point d'entrée. **Step 4 : Run** `npm run test -- --run` + `npx tsc -b` + `npm run build` — PASS.
- [ ] **Step 5 : interface-contracts** — charger la skill ; publier l'article docflow décrivant la **grammaire d'une vue** (exemple complet YAML, à destination des agents) et le contrat des routes `/blocks/{block}/list-views` (table + OpenAPI 3.1 embarqué), dans le bloc `documentation`. Renseigner `grammar.GRAMMAR_DOC` (Task 1) avec le lien `docflow://doc/<id>` de l'article.
- [ ] **Step 6 : Commit** `feat(front): espace Vues de liste du bloc + grammaire documentée`.

---

## Vérification de fin (avant « en revue »)

- [ ] `uv run --no-sync ruff check src/ tests/` + `uv run --no-sync mypy src/` verts.
- [ ] `uv run --no-sync pytest -q` vert (hors échecs pré-existants `test_template_*`, dossier `templates/` absent du bac à sable) ; aucune régression sur les fichiers de listage/documents/MCP.
- [ ] `npx tsc -b` + `npm run build` + `npm run test` verts.
- [ ] Migration `0086` appliquée sur base vierge ET existante, `apply` rejoué = no-op.
- [ ] Critères d'acceptation T1 cochés un par un — en particulier : la vue n'apparaît dans AUCUN listage/comptage d'objets (un test par site) ; création identique par interface, API et MCP ; refus actionnables (sans niveau 1, type/propriété inconnus, filtre tags sur propriété sans valeurs, display ≠ tags).
- [ ] `git diff` relu : aucun secret ; `saved_view`/`views/`/`viewsApi` **non modifiés** ; aucun slug de type/propriété/valeur écrit en dur.
- [ ] Article de grammaire publié et lié depuis `grammar.GRAMMAR_DOC`.
