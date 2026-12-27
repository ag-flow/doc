# docflow — Guide des fonctionnalités

> Ce document décrit l'ensemble des fonctionnalités disponibles dans docflow, telles qu'implémentées. Il s'adresse aux administrateurs, aux utilisateurs avancés et aux intégrateurs.

---

## Sommaire

1. [Philosophie générale](#1-philosophie-générale)
2. [Authentification et accès](#2-authentification-et-accès)
3. [Workspaces](#3-workspaces)
4. [Types fonctionnels et hiérarchie](#4-types-fonctionnels-et-hiérarchie)
5. [Propriétés et statuts](#5-propriétés-et-statuts)
6. [Documents et arborescence](#6-documents-et-arborescence)
7. [Blocs de données](#7-blocs-de-données)
8. [Liens et références](#8-liens-et-références)
9. [Export Markdown / Obsidian](#9-export-markdown--obsidian)
10. [Vues sauvegardées](#10-vues-sauvegardées)
11. [Webhooks](#11-webhooks)
12. [Automates (push HTTP)](#12-automates-push-http)
13. [Coffre de secrets](#13-coffre-de-secrets)
14. [OIDC Keycloak](#14-oidc-keycloak)
15. [Templates de structure](#15-templates-de-structure)
16. [Templates de contenu](#16-templates-de-contenu)
17. [API publique](#17-api-publique)
18. [Serveur MCP](#18-serveur-mcp)
19. [Administration des utilisateurs](#19-administration-des-utilisateurs)
20. [Adresse publique de l'instance](#20-adresse-publique-de-linstance)

---

## 1. Philosophie générale

docflow est une application de **gestion documentaire personnalisable**. Ses principes fondateurs :

- **Aucun concept métier câblé en dur.** Il n'existe pas de table « statut », de champ « priorité » ou de type « tâche ». Tout est défini par l'utilisateur via des types fonctionnels et des propriétés.
- **Le slug est la clé fonctionnelle stable.** Les labels sont renommables à loisir ; le code, les templates et les intégrations pointent toujours le slug.
- **Une seule base PostgreSQL.** Deux plans logiques : instance (admin, OIDC) et contenu (scopé par workspace). Pas de multi-base, pas d'ORM lourd.
- **Fail closed.** Aucun endpoint métier sans authentification. Aucune ressource d'un workspace accessible sans en avoir le droit.
- **Non-lock-in.** L'export Markdown permet de récupérer ses données à tout moment, ouvrable directement comme vault Obsidian.

---

## 2. Authentification et accès

### 2.1 Wizard de premier démarrage

Au premier lancement, l'instance est vierge. Un écran de **wizard** guide la création du premier compte administrateur :

- `GET /api/setup/status` — l'application signale si l'instance est initialisée ou non.
- `POST /api/setup/init-admin` — crée le compte bootstrap (email + mot de passe). **Cette route n'est disponible qu'une seule fois**, tant que l'instance n'est pas initialisée.

### 2.2 Login local

Le compte bootstrap (et tout compte admin créé ensuite) se connecte par email + mot de passe :

- Mot de passe haché en **argon2** (résistant aux GPU).
- Retourne un **JWT** (Bearer token) utilisé dans toutes les requêtes API.
- `POST /api/auth/login`
- `GET /api/auth/me` — profil de l'utilisateur connecté.

### 2.3 OIDC Keycloak

En complément du login local, un administrateur peut configurer une authentification via **Keycloak** (ou tout provider OIDC compatible) :

- Configuration in-app : issuer, client_id, client_secret (stocké en référence vault).
- Callback OIDC disponible à `POST /api/auth/oidc/callback`.
- **Le compte bootstrap reste toujours disponible** (break-glass permanent) même si OIDC est configuré.

### 2.4 Garde-fou anti-lock-out

Le dernier administrateur local actif avec un mot de passe valide **ne peut pas être désactivé ni supprimé**. Cette règle est vérifiée applicativement à chaque modification d'utilisateur.

### 2.5 RBAC

Deux rôles : `admin` et `superadmin`. Les opérations sensibles (OIDC, vault, gestion des utilisateurs) requièrent `superadmin`.

---

## 3. Workspaces

Un workspace est la **partition racine** de tout le contenu. Tout (types, documents, blocs, vues, webhooks, automates) est scopé dans un workspace.

### Opérations disponibles

| Action | Endpoint |
|--------|----------|
| Lister | `GET /api/workspaces` |
| Créer | `POST /api/workspaces` |
| Lire | `GET /api/workspaces/{slug}` |
| Modifier (label, description) | `PATCH /api/workspaces/{slug}` |
| Archiver | `POST /api/workspaces/{slug}/archive` |
| Supprimer | `DELETE /api/workspaces/{slug}` |

Le **slug est immuable** une fois créé. Le label est renommable. L'archivage masque le workspace sans supprimer les données.

---

## 4. Types fonctionnels et hiérarchie

Un **type fonctionnel** (ou `functional_type`) est une catégorie de document définie par l'utilisateur. Exemples : `epic`, `feature`, `tâche`, `décision`, `personne`.

### Hiérarchie

Les types s'organisent en **arbre parent-enfant** illimité (`epic ⊃ feature ⊃ tâche`). Cette hiérarchie est ensuite utilisée comme **contrainte miroir** dans les blocs de données (voir §7).

### Opérations

| Action | Endpoint |
|--------|----------|
| Lister (plat) | `GET /api/workspaces/{ws}/types` |
| Lister (enrichi avec propriétés) | `GET /api/workspaces/{ws}/types/rich` |
| Créer | `POST /api/workspaces/{ws}/types` |
| Lire | `GET /api/workspaces/{ws}/types/{slug}` |
| Modifier (label, parent, template) | `PATCH /api/workspaces/{ws}/types/{slug}` |
| Supprimer | `DELETE /api/workspaces/{ws}/types/{slug}` |

---

## 5. Propriétés et statuts

Chaque type fonctionnel peut porter des **propriétés typées**, définies par l'utilisateur. Il n'existe pas de champ « statut » câblé : le statut est simplement une propriété de type `restricted_list`.

### Types de propriété disponibles

| Type | Description | Stockage | Validation |
|------|-------------|----------|------------|
| `text` | Texte libre | `text` | — |
| `int` | Entier | `text` (repr. numérique) | `int()` strict |
| `float` | Décimal | `text` (repr. `.`) | `float()` strict |
| `date` | Date ISO `YYYY-MM-DD` | `text` | `date.fromisoformat()` |
| `bool` | Booléen | `"true"` / `"false"` | littéral exact |
| `url` | URL absolue | `text` | scheme `http`/`https` + netloc |
| `restricted_list` | Liste de valeurs autorisées | `allowed_value_ref` | slug de l'allowed_value |
| `reference` | Pointeur vers un autre document | UUID (doc cible) | existence + type cible optionnel |

### Contraintes applicatives

Sur les types `int`, `float` et `date` : contraintes `min` / `max` avec message d'erreur personnalisé.
Sur `text` : contrainte `pattern` (expression régulière).

### Valeurs autorisées (`restricted_list`)

Pour une propriété de type `restricted_list`, on définit un ensemble de valeurs autorisées (`slug`, `label`, `position`, `color`). C'est ainsi que l'on crée un statut (ex. `to-do`, `in-progress`, `done`).

### Propriété `reference`

La propriété `reference` permet de pointer un autre document du même workspace. Elle peut être contrainte à un type fonctionnel cible (`target_functional_type_slug`) : si défini, seuls les documents de ce type sont acceptés. La validation se fait à l'écriture ; si la cible est supprimée ultérieurement, la référence devient orpheline (détection possible, pas de blocage).

### Valeurs versionnées

Chaque valeur de propriété est **versionnée** (optimistic concurrency control) : chaque mise à jour porte un `expected_version` ; en cas de conflit, l'API retourne la valeur actuelle (version + valeur) pour que le client puisse trancher.

### CRUD propriétés

```
/api/workspaces/{ws}/types/{type}/properties
/api/workspaces/{ws}/types/{type}/properties/{prop}/allowed-values
/api/workspaces/{ws}/types/{type}/properties/{prop}/constraints
```

---

## 6. Documents et arborescence

Un document est une **page markdown** appartenant à un workspace. Il peut avoir un parent (arborescence libre) et un type fonctionnel.

### Création

`POST /api/workspaces/{ws}/documents` — champs : `title`, `content` (markdown), `parent_id` (optionnel), `functional_type_slug` (optionnel), `bloc_slug` (rattachement à un bloc).

Si le type fonctionnel possède un **template de contenu** (§16) et que le corps est vide, le contenu est pré-rempli automatiquement.

### Édition avec versioning (OCC)

`PATCH /api/workspaces/{ws}/documents/{id}` — le corps contient `expected_version`. Si la version en base a changé entre-temps, l'API retourne `409 Conflict` avec la version actuelle pour résolution manuelle.

### Arbre et navigation

Les documents s'organisent en arbre par le champ `parent`. L'API retourne la liste plate ; l'arbre est reconstitué côté client. La recherche full-text (`GET /documents/search?q=`) permet de trouver un document par son titre (compatible avec le picker de liens).

### Valeurs de propriétés

`GET /documents/{id}/values` — lit toutes les valeurs de propriétés du document.
`PUT /documents/{id}/values/{prop_slug}` — pose ou met à jour une valeur (avec `expected_version` pour l'OCC).

### Exposition publique

`PATCH /documents/{id}/exposed` — rend un document accessible sans authentification via l'API publique.

### Journal des changements

Chaque modification (contenu, valeur de propriété) est tracée dans `document_change_log`. Ce journal est la source de vérité pour les automates (§12).

`GET /api/workspaces/{ws}/changes` — flux des dernières modifications.

---

## 7. Blocs de données

Un **bloc de données** (`data_block`) est un conteneur de documents à l'intérieur d'un workspace. Il structure la navigation (comme un « projet » ou une « base »). Chaque bloc peut déclarer un type fonctionnel racine — ce qui active la **contrainte miroir** : les enfants doivent être d'un sous-type du type racine.

Exemple : un bloc `projets-2026` de type racine `epic` n'accepte que des documents `epic`, `feature` ou `tâche` (sous-types d'`epic`).

### Opérations

```
GET  /api/workspaces/{ws}/blocks
POST /api/workspaces/{ws}/blocks
GET  /api/workspaces/{ws}/blocks/{bloc}
PATCH /api/workspaces/{ws}/blocks/{bloc}
DELETE /api/workspaces/{ws}/blocks/{bloc}
PATCH /api/workspaces/{ws}/blocks/{bloc}/exposed
GET  /api/workspaces/{ws}/blocks/{bloc}/allowed-types
POST /api/workspaces/{ws}/blocks/{bloc}/documents      ← crée un doc rattaché au bloc
GET  /api/workspaces/{ws}/blocks/{bloc}/documents      ← docs du bloc
GET  /api/workspaces/{ws}/blocks/{bloc}/values         ← valeurs batch de tous les docs
```

### Vues de liste

Une **vue de liste** montre les objets d'un bloc autrement que la table par défaut : quels types, sur combien de niveaux, avec quelles colonnes. C'est un document du bloc (type de contenu `list-view`, grammaire décrite au § 15), invisible des listes et comptages d'objets. Distincte des vues sauvegardées (§ 10).

Sur la page du bloc, le sélecteur **Vues de liste** affiche une vue à la place de la table par défaut ; **Vue par défaut** y revient ; **Modifier la vue** ouvre son document. La vue choisie est dans l'URL (`?vl=<id>`) : elle se partage et survit au rechargement.

Chaque ligne, dans une vue comme dans la table par défaut, porte un bouton **Copier la référence** : le titre et le lien complet du document vont au presse-papier, sans l'ouvrir.

Ce que montre une vue :

- **Niveau 1** : les objets des types cités, où qu'ils soient dans le bloc. Sans `in` : tout le bloc à plat si la vue n'a qu'un niveau, ses racines si elle en a plusieurs.
- **Niveaux suivants** : sous chaque objet, ses descendants **les plus proches** des types cités (sans `in` : ses enfants directs). Les objets intermédiaires sont traversés sans être montrés ; la descente s'arrête au premier objet retenu. Un objet sans enfant reste affiché.
- **Colonnes** : celles des types que la vue peut montrer, dans l'ordre de déclaration. Deux colonnes de même slug n'en font qu'une, au libellé du premier type qui la déclare. Une cellule reste vide pour un type qui ne porte pas la propriété. Les valeurs s'éditent en place. Dans la grille, de gauche à droite : case à cocher (vue avec filtres), type, colonnes de listes fermées (statut, priorité…), titre, autres colonnes. La place d'une colonne se décide sur le type de sa propriété, jamais sur son slug. Une valeur de liste fermée s'affiche en pastille neutre avec un point de sa couleur (comme dans la table par défaut).
- **Tri** : par le serveur, jamais sur la seule page chargée. Par titre (défaut, croissant) ou par une colonne de la vue ; les valeurs autorisées dans leur ordre, les nombres et les dates comme tels ; sans valeur en dernier, dans les deux sens. Le tri s'applique à chaque niveau, à l'intérieur de chaque parent : un enfant ne sort jamais de son parent.
- **Pagination** : le niveau 1 par pages (« Charger plus ») ; les niveaux suivants arrivent complets.
- **Filtres en tête** (`filters:` de la vue, affichage `tags`) : une rangée de tags par filtre, un tag par valeur de la propriété **pour le type visé**, relue à chaque affichage (une valeur ajoutée depuis apparaît). Un filtre n'agit que sur les objets de son type, à n'importe quel niveau : plusieurs tags actifs d'un filtre = l'une des valeurs ; deux filtres sur un même type se cumulent ; un objet d'un autre type n'est jamais masqué. Un objet masqué l'est avec ce qui dépend de lui ; son parent reste affiché, même vide. Les tags actifs et le tri sont retenus par utilisateur et par vue (préférence du compte) et remis à la visite suivante ; un tag ou une colonne disparus de la vue depuis sont écartés. À la première ouverture, aucun tag n'est actif. La dernière vue choisie est retenue de même, par bloc : elle se rouvre quand on arrive sur le bloc sans réglage dans l'URL ; sinon l'URL prime. Filtrage par le serveur, donc juste au-delà d'une page, tri conservé.
- **Action en masse** (vue qui déclare des filtres) : une case par ligne et un bouton **Appliquer un tag** à deux états. Cocher un parent coche ses descendants affichés (un objet masqué par un filtre n'est pas reçu, donc pas coché ; un objet seulement replié l'est) ; cocher tous les enfants ne coche pas le parent. Bouton relâché, les tags filtrent ; enfoncé, cliquer un tag applique sa valeur **en une opération serveur** aux objets cochés **du type visé par son filtre**, et à eux seuls. Le bouton se relâche à la fin, réussite ou échec ; un message donne le nombre d'objets modifiés et de cochés laissés tels quels. Les cases restent cochées (**Tout décocher** les vide). Tout ou rien : un objet qui ne peut pas être écrit annule l'opération, le message le nomme. Chaque objet modifié passe par l'écriture unitaire d'une propriété : mêmes contrôles (valeurs autorisées du type, droits) et mêmes traces (journal, `auto_now`, event `propertyChanged`). Un objet déjà à la valeur n'est pas réécrit : rejouer l'action ne crée ni erreur ni doublon d'event.

La vue est revalidée à chaque affichage. Si un type ou une propriété cité a été supprimé depuis, elle répond 422 `{code: list_view_invalid, message, issues}` ; l'écran dit quoi corriger et propose de revenir à la vue par défaut.

```
GET  /api/workspaces/{ws}/blocks/{bloc}/list-views             ← vues du bloc
POST /api/workspaces/{ws}/blocks/{bloc}/list-views             ← créer une vue
GET  /api/workspaces/{ws}/blocks/{bloc}/list-views/{id}/rows   ← une page de la vue
       ?page=1&page_size=50 (≤ 100)&sort=title|<colonne>&dir=asc|desc
       &f=<rang du filtre>:<valeur>,<valeur>   (répétable : un par filtre actif)
POST /api/workspaces/{ws}/blocks/{bloc}/list-views/{id}/bulk-set   ← action en masse
       {"filter_index": 1, "value": "fait", "document_ids": [...], "filters": ["0:a_faire"]}
       → {"changed": 2, "unchanged": 1, "skipped": 1, "hidden": 0}
```

`/rows` : 404 si la vue n'est pas une vue de ce bloc, 422 si le tri n'est ni `title` ni une colonne de la vue, ou si un `f` est illisible, vise un rang que la vue ne déclare pas ou une valeur absente des tags du filtre. Chaque colonne de la réponse porte `slug`, `label` et `type` (type de la propriété, celui du premier type qui la déclare). La réponse porte aussi `filters` : pour chaque filtre, son type, sa propriété, ses tags (`slug`, `label`, `color`) et ceux qui sont actifs. Droits de lecture du bloc.

`/bulk-set` : applique le tag `value` du filtre de rang `filter_index` aux `document_ids` (2000 au plus), en une transaction. `filters` porte les tags actifs au moment du clic, sous la forme de `f` : le serveur recalcule ce que la vue affiche avec eux, toutes pages confondues, et ne modifie que ces objets. Bilan : `changed` (écrits), `unchanged` (déjà à la valeur), `skipped` (d'un autre type que le filtre), `hidden` (plus affichés par la vue). 404 si la vue n'est pas de ce bloc ; 422 — et rien n'est modifié — si le rang ou la valeur n'est pas un tag de la vue, si un `filters` est illisible, si un id n'est pas un objet du bloc, ou si une écriture est refusée (le message nomme l'objet). Droits d'écriture du bloc (clé API en écriture). Non exposé en MCP.

---

## 8. Liens et références

### 8.1 Liens de contenu (markdown)

Dans l'éditeur, un lien vers un autre document s'insère via `/link` : un picker recherche les documents par titre et insère `[Titre du doc](docflow://doc/{uuid})`. Au save, ces liens sont **extraits** et stockés dans `document_reference` (FK molle : la cible peut disparaître sans blocage).

### 8.2 Liens cassés

Un rapport des liens brisés est disponible :
- `GET /api/workspaces/{ws}/broken-links` — liste agrégée par bloc avec compteur.
- `GET /api/workspaces/{ws}/blocs/{bloc}/broken-links` — détail (document source, label du lien cassé).

### 8.3 Backlinks (références inverses)

Pour tout document, on peut obtenir la liste des documents qui **le citent** :

`GET /api/workspaces/{ws}/documents/{id}/backlinks`

Retourne : source_id, source_title, source_type, bloc, target_label. Le titre de la source est **live** (jointure en temps réel, pas un libellé figé).

Le panneau **« Référencé par »** dans l'éditeur affiche ces backlinks avec navigation vers la source.

### 8.4 Propriété `reference` (relation structurée)

Contrairement aux liens de contenu (souples, dans le markdown), la propriété `reference` est une **relation structurée** : portée par une propriété définie, validée à l'écriture, filtrable dans les vues sauvegardées, visible en backlink. C'est l'équivalent de la « relation to database » de Notion.

---

## 9. Export Markdown / Obsidian

`GET /api/workspaces/{ws}/export?scope=workspace`
`GET /api/workspaces/{ws}/export?scope=bloc&bloc={bloc_slug}`

Retourne une **archive ZIP** structurée en arbre de fichiers Markdown, ouvrable directement comme vault Obsidian ou graphe Logseq.

### Structure de l'archive

```
<workspace-slug>/
  <bloc-slug>/
    Doc-racine.md
    Doc-racine/
      Enfant-1.md
      Enfant-2.md
```

### Chaque fichier Markdown contient

Un **frontmatter YAML** avec :

```yaml
---
docflow_id: 4f3c…        # identité stable pour un futur round-trip
title: "Spec auth"
type: feature            # slug du type fonctionnel
statut: "Prêt pour dev"  # restricted_list → label affiché
echeance: 2026-09-15     # date
publie: false            # bool
charge: 3.5              # float
---
```

Suivi du **contenu markdown** du document, avec les liens `docflow://doc/{id}` vers des documents dans le périmètre d'export **réécrits en wikilinks** `[[Titre]]` (compatibles Obsidian). Les liens hors périmètre sont conservés tels quels.

**Aucune migration** — l'export est en lecture seule.

---

## 10. Vues sauvegardées

Une vue sauvegardée est une **requête nommée** sur les documents d'un workspace (ou d'un bloc) : filtres, tri, colonnes, layout. Elle peut être partagée (visible par tous) ou privée (visible par son créateur uniquement).

### Layouts

- **table** — liste tabulaire avec colonnes configurables.
- **board (kanban)** — colonnes groupées par une propriété `restricted_list` (statut).

### Filtres (conjonction AND)

Chaque prédicat porte sur un champ intégré ou une propriété :

| Champ | Opérateurs disponibles |
|-------|----------------------|
| `@title` | `contains`, `is_empty`, `not_empty` |
| `@type` | `is`, `is_not` |
| `@bloc` | `is`, `is_not` |
| Propriété `text` | `contains`, `is_empty`, `not_empty`, `is`, `is_not` |
| Propriété `int`/`float` | `=`, `!=`, `<`, `<=`, `>`, `>=`, `between`, `is_empty` |
| Propriété `date` | `before`, `after`, `on`, `between`, `is_empty` |
| Propriété `bool` | `is_true`, `is_false`, `is_empty` |
| Propriété `restricted_list` | `is`, `is_not`, `in`, `is_empty` |
| Propriété `reference` | `is`, `is_not`, `is_empty` |

Tous les prédicats sont **entièrement paramétrés** en base (jamais d'interpolation de chaîne dans le SQL).

### Opérations

```
GET  /api/workspaces/{ws}/views
POST /api/workspaces/{ws}/views
GET  /api/workspaces/{ws}/views/{slug}
PATCH /api/workspaces/{ws}/views/{slug}
DELETE /api/workspaces/{ws}/views/{slug}
GET  /api/workspaces/{ws}/views/{slug}/resolve   ← exécute la vue, retourne les docs
```

---

## 11. Webhooks

Les webhooks envoient une notification HTTP à une URL externe quand un document est créé, modifié ou supprimé.

### Événements

- `document.created`
- `document.updated`
- `document.deleted`

### Fonctionnalités

- Headers personnalisés (avec support des références vault pour les tokens d'authentification).
- Activation/désactivation sans suppression.
- Ping de test (`POST /webhooks/{id}/test`) : envoie un payload de test et retourne le status HTTP + erreur éventuelle.
- Livraison **best-effort** (pas de retry garanti). Pour des intégrations critiques, préférer les automates.

### Opérations

```
GET  /api/workspaces/{ws}/webhooks
POST /api/workspaces/{ws}/webhooks
GET  /api/workspaces/{ws}/webhooks/{id}
PATCH /api/workspaces/{ws}/webhooks/{id}
DELETE /api/workspaces/{ws}/webhooks/{id}
POST /api/workspaces/{ws}/webhooks/{id}/test
```

---

## 12. Automates (push HTTP)

Les automates déclenchent des appels HTTP vers des APIs externes quand un document change, avec un **curseur de journal** qui garantit qu'aucun changement n'est manqué (contrairement aux webhooks, qui sont best-effort).

### Principe

Un worker de fond (`worker_loop`) suit `document_change_log` via un curseur par automate. Quand un document trigger une condition (`on_create`, `on_update`), l'automate construit un appel HTTP avec un template de body et l'envoie.

### Contrats OpenAPI

Un automate peut être lié à un **contrat OpenAPI** importé dans l'application. Le contrat décrit les opérations disponibles (method, path, paramètres, schéma du body). L'utilisateur sélectionne une opération et configure le body template avec des variables (`{id_document}`, `{content}`, `{title}`…).

### Variables de substitution dans le body template

| Variable | Valeur |
|----------|--------|
| `{id_document}` | UUID du document |
| `{content}` | Contenu markdown du document |
| `{title}` | Titre du document |

### Cas d'usage principal

**Réindexation dans agflow-rag** : quand un document est modifié, l'automate appelle `POST /workspaces/{rag_ws}/index` pour maintenir l'index de recherche sémantique à jour.

### Fonctionnalités

- Délai de débounce (`delay_minutes`) : attend N minutes après la dernière **modification réelle** du document avant d'exécuter (absorbe les rafales d'éditions). Un push manuel (« Push events », event `refreshed`) n'est pas une modification : sur un document au calme, il part au tick suivant ; sur un document modifié récemment, il attend la fin du délai de cette modification.
- Headers avec références vault (token d'auth jamais en clair).
- Historique des exécutions avec statut (`GET /automations/{id}/runs`).
- Rejeu d'une exécution (`POST /automations/{id}/runs/{run_id}/replay`).
- Déduplication garantie par la base : `UNIQUE(automation_ref, document_ref, document_version)`.

### Opérations

```
GET  /api/workspaces/{ws}/automations
POST /api/workspaces/{ws}/automations
GET  /api/workspaces/{ws}/automations/{id}
PATCH /api/workspaces/{ws}/automations/{id}
DELETE /api/workspaces/{ws}/automations/{id}
GET  /api/workspaces/{ws}/automations/{id}/runs
POST /api/workspaces/{ws}/automations/{id}/runs/{run_id}/replay
```

---

## 13. Coffre de secrets

Les secrets (tokens d'API, mots de passe, client_secret OIDC…) ne sont jamais stockés en clair. docflow supporte deux mécanismes :

### Wallets Harpocrate

Connexion à un serveur **Harpocrate** (gestionnaire de secrets E2E). Un wallet est référencé par un nom et une clé d'API. Les valeurs secrètes utilisent ensuite la syntaxe `${vault://nom-du-wallet:/chemin/du-secret}` — résolue à l'exécution, jamais logguée.

### Secrets locaux

Secrets stockés chiffrés dans la base docflow elle-même (chiffrement AES-GCM via `ENCRYPTION_KEY`). Utiles pour des secrets simples sans déploiement Harpocrate.

### Opérations

```
GET  /api/admin/vault/wallets
POST /api/admin/vault/wallets
DELETE /api/admin/vault/wallets/{id}
GET  /api/admin/secrets
POST /api/admin/secrets
DELETE /api/admin/secrets/{id}
```

---

## 14. OIDC Keycloak

docflow peut déléguer l'authentification à un provider OIDC (Keycloak, Auth0, etc.).

### Configuration

Via l'interface admin (superadmin requis) :
- **Issuer** : URL du provider OIDC.
- **Client ID** et **Client Secret** (stocké en référence vault, jamais en clair).
- Activation/désactivation sans perte de configuration.

Les utilisateurs OIDC sont **provisionnés à la volée** à la première connexion. Le compte bootstrap local reste toujours accessible (break-glass).

### Opérations

```
GET /api/admin/oidc         ← lecture config (superadmin)
PUT /api/admin/oidc         ← création/modification
GET /api/auth/oidc/config   ← config publique pour le frontend
GET /api/auth/methods       ← méthodes disponibles (local, oidc, needs_setup)
POST /api/auth/oidc/callback ← callback OAuth2
```

---

## 15. Templates de structure

Un template de structure définit un ensemble de types fonctionnels (propriétés, valeurs autorisées, hiérarchie, héritage) et, en option, des **vues de liste** à déposer dans les blocs de ces types. Il s'importe dans un workspace en une seule opération : c'est l'équivalent d'un « starter kit » de workspace. Un template ne crée pas de bloc.

Les templates vivent dans la **bibliothèque du serveur** (`/app/templates`, volume persistant de la stack). On les y installe depuis la galerie en ligne, par envoi de fichier ou par l'API. L'import est **additif et idempotent** : le rejouer ne crée aucun doublon et ne supprime jamais rien, ni type ni vue.

### Déclarer des vues de liste

Un template cite ses vues par la clé racine optionnelle `list_views` : une liste de slugs, sans doublon. Clé absente ou vide : aucune vue, le template s'importe comme avant.

```yaml
version: 2
template: mon-template
label: Mon template
list_views: [backlog, documentation]
functional_types:
  - slug: epic
    # …
```

Un slug de vue suit la règle des slugs de documents, raccourcie pour laisser la place à un suffixe : 2 à 76 caractères, minuscules, chiffres et tirets, alphanumérique aux deux bouts (pas de `_`). Il est validé avant tout usage comme nom de fichier ou dans une URL.

Le contenu de chaque vue vit dans un dossier frère `<template>.views/`, un fichier `<vue>.yaml` par slug cité :

```
mon-template.yaml
mon-template.views/
├── backlog.yaml
└── documentation.yaml
```

Un fichier de vue suit telle quelle la grammaire des vues de liste (codec `list-view`) :

```yaml
name: Backlog              # obligatoire : titre de la vue déposée
levels:                    # obligatoire, au moins un niveau
  - in: [epic]             # types du niveau ; omis = tout
  - in: [feature, bug]
columns:                   # propriétés affichées, par type
  epic: [statut]
  bug: [statut, severite]
filters:                   # optionnel
  - property: statut
    type: epic
    display: tags          # seule valeur admise
```

Deux niveaux de validation :

- **Forme**, sans workspace : à l'entrée dans la bibliothèque (galerie, envoi, `POST`/`PUT`), au téléchargement, à l'export et à l'import. Une vue citée dont le fichier manque, ou dont le YAML est illisible ou mal formé, fait refuser le template entier : 422 `{message, file, issues}`, `file` = `<template>.views/<vue>.yaml`.
- **Renvois**, à l'import : chaque type et propriété cités doivent exister dans le workspace ou être apportés par le template ; un filtre `tags` exige une propriété `restricted_list` à valeurs. Sinon l'import entier est refusé, types compris.

Un fichier de `<template>.views/` que `list_views` ne cite pas est ignoré, avec un avertissement. Les vues n'entrent pas dans le diff des types : en ajouter ou en changer ne crée jamais de conflit d'import.

### Formes de circulation

| Où | Forme |
|---|---|
| Au repos (bibliothèque serveur, galerie) | Dossier : `<template>.yaml` + `<template>.views/<vue>.yaml` |
| Fichiers (envoi, téléchargement) | `.zip` reprenant cette disposition ; template sans vue : `.yaml` seul |
| JSON (REST) et MCP | Enveloppe `views: {<vue>: <yaml>}` à côté de `yaml_content` |

**Archive `.zip`** : exactement un `<template>.yaml` à la racine (son nom est le slug du template) et, à plat, les `<template>.views/<vue>.yaml`. Tout écart est refusé en 422 `{message, entry}` qui nomme l'entrée : chemin hors disposition, `..`, chemin absolu ou séparateur `\`, lien symbolique, entrée chiffrée, doublon, dossier imbriqué, nom de vue invalide, archive corrompue. Bornes : 4 Mio reçus, 256 entrées, 1 Mio par fichier et 8 Mio au total une fois décompressée (413 au-delà). Un fichier `.views/` non cité est ignoré et signalé dans `warnings`. Un `.yaml` seul ne peut pas citer de vue : un template qui en cite s'envoie en `.zip`.

**Enveloppe JSON** : `POST /api/templates` et `PUT /api/templates/{slug}/yaml` acceptent `{yaml_content, views?}`. Sur `PUT`, `views` absent garde les fichiers de vues tels quels (ils doivent porter les vues que le nouveau YAML cite) ; `views` présent remplace exactement le dossier (`{}` le retire). Une vue fournie mais non citée est refusée (422). En lecture, `GET /api/templates/{slug}/source` et l'outil MCP `get_template_yaml` rendent `{template, yaml_content, views}` (une vue manquante n'empêche pas la lecture) ; `GET /api/templates/{slug}/yaml` reste le texte brut du YAML. L'export JSON aplati (`/export`, outil MCP `export_template`) embarque `requires`, `list_views` et `views`.

Dans tous les cas, tout est validé avant la première écriture : un refus laisse la bibliothèque intacte.

### Import dans un workspace

L'import résout l'héritage, calcule le diff avec le workspace et n'applique que des **ajouts** (types, propriétés) et des **mises à jour douces** (libellés). Une version inférieure à celle déjà importée est refusée (409) ; un conflit bloquant rend 422 avec la liste des conflits. Les vues de liste sont traitées ensuite, **dans la même transaction**, y compris quand les types sont déjà à jour (`no_op`) : réappliquer un template à la même version réconcilie ses vues.

**Blocs cibles.** Les vues vont dans les blocs du workspace dont le type vient du template. Un bloc reçoit une vue si l'arborescence de son type (le type et ses descendants) contient **tous** les types que la vue cite (`levels[].in`, clés de `columns`, `filters[].type`). Une vue qui ne cite aucun type va dans tous les blocs du template. Ainsi, une vue qui cite `epic` et `feature` va dans les blocs `epic`, pas dans les blocs `section`.

**Plan vue par vue.** Pour chaque bloc × vue, l'import classe la situation d'après la trace de ce que le template a déjà déposé dans ce bloc :

| Situation dans le bloc | `plan` | Sans réponse (API, MCP) |
|---|---|---|
| Jamais déposée, aucune vue de ce slug | `deposit` | déposée |
| Jamais déposée, une vue faite main porte ce slug | `skipped_manual` | intouchée |
| Déposée, identique au template | `unchanged` | rien |
| Déposée, différente du template (modifiée dans le bloc ou changée dans le template) | `ask_overwrite` | `keep` : gardée |
| Déposée puis supprimée, slug libre dans le bloc | `ask_restore` | `restore` : remise |
| Déposée puis supprimée, slug repris par une vue faite main | `skipped_manual` | intouchée |

- « Différente » veut dire modifiée dans le bloc **ou** changée dans le template depuis le dépôt : dans les deux cas, la vue n'est jamais écrasée sans réponse explicite `overwrite`. `ask_overwrite` dit d'où vient l'écart : `locally_modified` (modifiée dans le bloc), `template_changed` (changée dans le template). La comparaison porte sur le contenu lu, pas sur sa mise en forme : indentation, commentaires et ordre des clés ne comptent pas (l'ordre d'une liste compte).
- Réponses admises : `overwrite` ou `keep` pour `ask_overwrite`, `restore` ou `skip` pour `ask_restore`. Après `keep` ou `skip`, la question revient à chaque import tant que la situation dure.
- Dépôt et remise : la vue devient un document de vue du bloc, de titre son `name` et de slug celui de la vue, suffixé (`backlog-2`…) s'il est déjà pris ailleurs dans le workspace (le slug d'un document racine est unique par workspace). La remise re-vérifie le slug dans le bloc juste avant d'écrire.
- La trace suit le document par son identifiant : renommer une vue déposée ne la détache pas du template.

**Requête.** `POST /api/workspaces/{ws}/templates/import`, ou l'outil MCP `import_template` (mêmes champs) :

```json
{
  "template": "mon-template",
  "dry_run": false,
  "list_view_decisions": { "backlog-equipe": { "backlog": "overwrite" } },
  "require_list_view_decisions": false
}
```

- `list_view_decisions` (défaut `{}`) : réponses `{bloc: {vue: décision}}`, vue par vue. Une réponse absente vaut le défaut (`keep`, `restore`). Une réponse qui vise un bloc ou une vue inconnus, une vue sans question, ou qui ne s'applique pas à la question posée est refusée : 422 `{"message": "décisions de vues refusées", "issues": […]}`, toutes les erreurs d'un coup, rien d'écrit.
- `require_list_view_decisions` (défaut `false`) : aucun défaut ne répond. Une question sans réponse, ou une réponse qui ne s'applique plus parce que la situation a changé depuis le `dry_run`, refuse l'import réel en 422 sans rien écrire, types compris. Le refus porte `message`, `issues`, `unanswered` (`[{block, view, plan}]`) et `list_view_plan` (le plan courant, pour reposer les questions). Sans effet en `dry_run`. L'interface l'envoie toujours.
- `dry_run` : même chemin, rien n'est écrit. Le plan annonce, vue par vue, l'action qui serait faite avec les réponses fournies et le slug qui serait posé.

**Réponse.** `{applied, no_op, adds, soft_updates, list_view_plan}` (le MCP ajoute `dry_run`). Chaque ligne de `list_view_plan` porte `block`, `view`, `plan`, `action` (`deposited`, `overwritten`, `restored`, `kept`, `skipped`, `none`), `decision` (réponse retenue, donnée ou par défaut), `document_id`, `document_slug`, et `locally_modified` / `template_changed` pour `ask_overwrite`. Côté MCP, un refus est une erreur `invalid` dont `error_detail` porte les mêmes champs.

La CLI `uv run python -m docflow.templates --workspace <ws> --file <chemin> [--dry-run]` lit le dossier `<slug>.views/` voisin et applique les défauts : elle ne pose aucune question.

### Dépôt à la création d'un bloc

Créer un bloc (interface, `POST /api/workspaces/{ws}/blocks`, outil MCP `create_block`, avec ou sans `template_slug`) dépose dans ce bloc les vues du template de son type qui le visent, dans la transaction de création. Ces vues sont lues dans la copie faite au workspace par le dernier import appliqué (`no_op` compris), jamais dans la bibliothèque, dont le contenu a pu changer depuis. Un workspace qui a importé le template avant qu'il ne cite des vues n'a pas encore de copie : réappliquer ou mettre à jour le template d'abord.

Une vue devenue invalide pour le workspace n'est pas déposée (avertissement journalisé) et le bloc est créé ; le prochain import la refusera.

Avec `template_slug`, la création s'assure d'abord que les types du template existent dans le workspace et, si une version est réellement importée, met à jour la copie des vues du workspace. Elle ne dépose des vues que dans le bloc créé : les autres blocs du template ne sont pas touchés, leurs questions attendent le prochain import.

### Garanties

- **Idempotence** : rejouer le même import ne crée aucune vue en double, n'en modifie aucune et ne pose aucune question.
- **Vue faite main jamais touchée** : seule une vue déposée par le template peut être écrasée ou remise. Une vue créée à la main, même homonyme, reste intacte et est signalée (`skipped_manual`).
- **Refus sans dépôt partiel** : une vue absente ou invalide, une réponse refusée ou une question sans la réponse exigée annulent tout l'import, types compris. Le message nomme le fichier ou la vue à corriger.
- **Rien n'est supprimé** : une vue retirée de `list_views` dans une nouvelle version est ignorée. Elle reste dans les blocs où elle a été déposée, avec sa trace, et n'est plus déposée dans les nouveaux blocs. Une vue nouvelle est déposée à côté des vues existantes.
- Supprimer un bloc emporte ses traces. Supprimer une vue déposée la marque « supprimée » : le prochain import pose la question `ask_restore`.

### Mise à jour groupée

Un utilisateur met à jour en une fois les templates de **tous les workspaces dont il est propriétaire**, au lieu de passer workspace par workspace.

- **Périmètre** : workspaces dont l'utilisateur est le propriétaire (`owner_id`), non archivés. Être admin ne l'élargit pas ; un membre, même de rôle `owner`, n'est pas concerné. Un workspace archivé est en lecture seule : il est écarté.
- **Candidats** : chaque template importé dont la bibliothèque porte une version plus récente. Un template retiré de la bibliothèque n'est pas proposé.
- **Ordre** : dans un workspace, un template requis par un autre (`requires`) passe avant lui.
- **Règle prudente**, appliquée aux vues de liste sans poser de question : une vue modifiée dans un bloc est gardée ; une vue supprimée n'est pas remise ; une vue intacte dans le bloc que seul le template a changée est écrasée (sinon les vues resteraient figées à leur premier dépôt). Le reste suit l'import ordinaire : ajouts et mises à jour douces seulement.
- **Aperçu** : chaque mise à jour est jouée pour de vrai, workspace par workspace, dans une transaction annulée à la fin. Un template dépendant s'analyse donc sur l'état que la mise à jour de sa dépendance produit. Rien n'est écrit. Chaque entrée sort `ready` ou `blocked` (avec la raison : conflits bloquants, template modifié dans la bibliothèque pendant l'analyse…), avec le nombre d'ajouts et les vues laissées telles quelles (`untouched_views` : `{block, view, situation: modified|deleted}`).
- **Exécution** : seule la liste confirmée est exécutée, dans l'ordre des candidats. Chaque couple workspace × template a sa transaction : un échec n'écrit rien pour lui et n'arrête pas les autres. Avant d'écrire, le couple est revérifié ; il est ignoré (`skipped`) si le workspace n'existe pas ou n'appartient pas à l'appelant (même message dans les deux cas, pour ne pas révéler qu'un workspace existe), s'il est archivé, ou si la version importée ou celle de la bibliothèque a changé depuis l'aperçu. Un import refusé (conflit bloquant, fichier du template réécrit pendant l'opération) donne `failed`. Statuts : `updated`, `skipped`, `failed`, avec la raison. Rejouée, la même liste n'écrit plus rien.

Pour remplacer une vue gardée ou remettre une vue supprimée : **Réappliquer** le template dans le workspace concerné, qui pose la question vue par vue.

### Interface

- Écran **Types fonctionnels** du workspace : **Importer un template**, **Mettre à jour** (la bibliothèque a une version plus récente) et **Réappliquer** (même version) suivent le même parcours. Un `dry_run` d'abord ; si le plan pose des questions, un dialogue demande une réponse par bloc × vue, sans rien présélectionner, et l'import reste bloqué tant qu'une réponse manque. **Annuler** n'importe rien. Si la situation change pendant le dialogue au point de poser une question nouvelle ou de rendre une réponse caduque, l'import est refusé sans écriture, une nouvelle analyse rouvre le dialogue et seules les réponses aux mêmes questions (même bloc, même vue, même type de question) sont reprises.
- Écran **Workspaces** : **Mettre à jour mes templates (N)** n'apparaît que s'il y a au moins une mise à jour candidate. La fenêtre montre l'aperçu par workspace ; **Mettre à jour N templates** n'envoie que les entrées prêtes, puis affiche le bilan.
- Écran **Templates** : colonne **Vues de liste**, envoi `.yaml` / `.zip`, téléchargement du fichier source, export JSON aplati, édition du YAML (sans les vues : leurs fichiers sont gardés) et diff de galerie qui liste les vues ajoutées, modifiées et retirées.

### Opérations

```
GET    /api/templates                         ← liste (slug, version, types, list_views, blocs)
POST   /api/templates                         ← installe : {yaml_content, views?}
POST   /api/templates/upload                  ← installe depuis un .yaml ou un .zip (multipart, champ file)
GET    /api/templates/{slug}/yaml             ← YAML source, texte brut
GET    /api/templates/{slug}/source           ← {template, yaml_content, views}
PUT    /api/templates/{slug}/yaml             ← remplace : {yaml_content, views?}
GET    /api/templates/{slug}/download         ← fichier source : .zip s'il cite des vues, sinon .yaml
GET    /api/templates/{slug}/export           ← JSON aplati (héritage résolu, vues comprises)
DELETE /api/templates/{slug}                  ← supprime le template et son dossier de vues (409 si des blocs l'utilisent)
GET    /api/templates/gallery/config          ← URL de galerie par défaut (GALLERY_URL)
GET    /api/templates/gallery/sources         ← sources de galerie enregistrées
POST   /api/templates/gallery/sources
DELETE /api/templates/gallery/sources/{id}
GET    /api/templates/gallery?source_url=…    ← catalogue distant comparé à la bibliothèque
POST   /api/templates/gallery/pull/diff       ← ce qu'une mise à jour changerait (types, propriétés, vues)
POST   /api/templates/gallery/pull            ← installe ou met à jour depuis la galerie
POST   /api/workspaces/{ws}/templates/import  ← import dans un workspace
GET    /api/workspaces/{ws}/templates         ← templates importés dans le workspace, avec leur version
GET    /api/me/template-updates               ← mises à jour candidates de mes workspaces (sans analyse)
GET    /api/me/template-updates/preview       ← aperçu simulé, rien n'est écrit
POST   /api/me/template-updates/apply         ← exécute la liste confirmée : {items: [{workspace, template, from_version, to_version}]}
```

Toutes ces routes exigent l'authentification. La bibliothèque étant commune à toute l'instance, **l'installer, la modifier ou la supprimer, et toute la galerie, exigent le rôle admin** (`POST /api/templates`, `/upload`, `PUT …/yaml`, `DELETE`, et toutes les routes `/api/templates/gallery…` : consulter la galerie fait télécharger au serveur une URL de l'appelant) ; une clé API doit en plus avoir un profil admin. Sinon : 403, rien n'est écrit. Lire la bibliothèque (`GET /api/templates`, `…/yaml`, `/source`, `/download`, `/export`) et importer dans un workspace accessible restent ouverts à tout utilisateur authentifié. `POST /api/templates` et `/upload` ne font que créer : un slug déjà installé est refusé (409) ; on met à jour par `PUT` ou par la galerie. Le pull de galerie tire `<template>.yaml` puis chaque `<template>.views/<vue>.yaml` cité et valide tout avant d'écrire ; il ne touche à aucun workspace (les vues arrivent dans les blocs au prochain import). L'import est interdit aux clés API non-admin, comme `create_block` avec `template_slug`. La mise à jour groupée (`/api/me/template-updates…`) est ouverte à tout utilisateur authentifié, sur ses propres workspaces ; une clé API doit avoir un profil admin (403 sinon). `apply` accepte au plus 1000 entrées, sans doublon, avec `to_version` > `from_version` (422 sinon).

Outils MCP : `list_templates` (avec `list_views`), `get_template_yaml`, `export_template`, `import_template` (`dry_run`, `list_view_decisions`, `require_list_view_decisions`), `create_block` (`template_slug`), `preview_template_updates` et `apply_template_updates` (`items`) — mêmes règles que les routes `/api/me/template-updates`, refusés à une clé API non admin.

---

## 16. Templates de contenu

Un **template de contenu** est un squelette markdown associé à un type fonctionnel. Quand un document est créé avec ce type et que le corps est vide, le contenu est **pré-rempli automatiquement** avec le template.

### Variables disponibles

| Variable | Valeur insérée |
|----------|---------------|
| `{{title}}` | Titre du document |
| `{{date}}` | Date du jour (ISO `YYYY-MM-DD`) |

Les variables inconnues sont conservées telles quelles (pas d'erreur). Le template est un **point de départ**, pas une contrainte : l'utilisateur édite librement ensuite. Modifier le template d'un type **n'altère pas** les documents déjà créés.

### Configuration

Via l'interface `TypesAdmin` → onglet du type → champ "Modèle de contenu".

API : `PATCH /api/workspaces/{ws}/types/{slug}` avec `{ "content_template": "# {{title}}\n\n## Contexte\n" }`.

---

## 17. API publique

Certains documents peuvent être exposés publiquement (sans authentification) en activant le flag `exposed`. L'API publique est accessible sous le préfixe `/pub`.

```
GET /pub/documents/{doc_id}          ← document exposé
GET /pub/documents/{doc_id}/children ← enfants exposés
```

Seuls les documents avec `exposed = true` sont accessibles. Les documents non exposés retournent 404.

---

## 18. Serveur MCP

docflow expose un **serveur MCP** (Model Context Protocol) permettant à des agents IA (Claude, etc.) d'interagir avec le store en lecture et en écriture sous le même RBAC.

Connexion SSE : `GET /api/mcp/sse`
Messages : `POST /api/mcp/messages`

Le serveur est configuré au démarrage de l'application et partage le pool de connexions PostgreSQL.

---

## 19. Administration des utilisateurs

Les comptes admin locaux sont gérés via l'interface d'administration.

### Opérations

```
GET  /api/admin/users
POST /api/admin/users
GET  /api/admin/users/{id}
PATCH /api/admin/users/{id}        ← label, email, disabled, is_superadmin
POST /api/admin/users/{id}/password ← reset du mot de passe
DELETE /api/admin/users/{id}
```

### Garde-fous

- Le dernier admin local actif avec mot de passe **ne peut pas être supprimé ni désactivé** (anti-lock-out vérifié applicativement à chaque opération).
- Un utilisateur ne peut pas se supprimer lui-même.
- La promotion/révocation `superadmin` est réservée aux superadmins.

---

## Annexe — Composants d'affichage (df-timeline, df-chart)

Composants d'illustration rendus nativement dans l'éditeur et en lecture
(publique comprise), insérables via le menu `/` ou émis par un agent. La
source reste **en clair dans le markdown** (fence ```` ```df-<type> ````,
attributs `clé="valeur"`, corps « records » : une ligne = un enregistrement,
champs séparés par `|`).

- `df-timeline` : chronologie d'étapes (`titre | description`), numérotation
  positionnelle, attributs `title` et `label`.
- `df-chart` : graphique SVG natif (`pie` | `donut` | `bar` | `line`),
  `format="percent"` avec contrôle de somme, multi-séries via `header="true"`.
  Attribut `source` réservé (branchement dataset futur).
- Validation zod + dégradation : ligne malformée → badge « n ligne(s)
  ignorée(s) », type inconnu → rendu tabulaire ; jamais d'échec silencieux.
- Chrome commun à tous les blocs custom (mermaid et dataset inclus) : titre,
  copier la source, télécharger (SVG ou `.md`).

Grammaire complète : [`composants-affichage.md`](composants-affichage.md).

---

## Annexe — Contrats OpenAPI

Les contrats OpenAPI permettent de décrire des APIs externes et de les référencer dans les automates.

```
GET  /api/admin/contracts
POST /api/admin/contracts
GET  /api/admin/contracts/{id}       ← avec opérations parsées et body_skeleton
POST /api/admin/contracts/{id}/refresh ← recharge depuis source_url
PATCH /api/admin/contracts/{id}
DELETE /api/admin/contracts/{id}
```

---

## Annexe — Réactions et commentaires

Les documents supportent des réactions (like/dislike) et des commentaires.

- `GET  /api/workspaces/{ws}/documents/{id}/reactions`
- `POST /api/workspaces/{ws}/documents/{id}/reactions`
- `GET  /api/workspaces/{ws}/documents/{id}/comments`
- `POST /api/workspaces/{ws}/documents/{id}/comments`
- Les commentaires supportent eux-mêmes des réactions.

---

*Document généré depuis les specs et l'implémentation. Dernière mise à jour : 2026-06-28.*

---

## 20. Adresse publique de l'instance

Adresse par laquelle l'instance est jointe de l'extérieur (ex. `https://doc.example.org`). Elle préfixe les liens `{doc_url}` des automates, les liens signés et de dépôt d'artefacts, le retour de connexion Vault, les métadonnées OAuth de la surface MCP et le `servers` du contrat OpenAPI.

Un superadmin la règle depuis **Administration → Adresse publique**. Elle prend effet **sans redémarrage**. Ordre de résolution :

1. `PUBLIC_BASE_URL` (fichier `.env`), prioritaire : la page l'affiche alors en lecture seule ;
2. le réglage de l'interface ;
3. à défaut, un repli non garanti : la base de la requête en cours, ou pour les automates la dernière adresse publique vue par le proxy (`X-Forwarded-Host`) ;
4. sinon aucune : `{doc_url}` part **vide** et le journal le signale (`automation_doc_url_empty`).

Les liens d'artefacts ne suivent que les rangs 1 et 2 : sans adresse réglée, ils restent relatifs. Une adresse locale, l'origine de preview, un chemin ou des identifiants dans l'adresse sont refusés. Chaque changement est journalisé (`public_base_url_changed` : auteur, ancienne et nouvelle valeur).

```
GET    /api/admin/public-address         ← adresse utilisée, origine, valeur réglée (superadmin)
POST   /api/admin/public-address/check   ← valide une adresse sans l'enregistrer
PUT    /api/admin/public-address         ← 422 si invalide, 409 si PUBLIC_BASE_URL est posé
DELETE /api/admin/public-address         ← efface le réglage
```
