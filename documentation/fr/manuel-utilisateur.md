# Manuel utilisateur — docflow

## Sommaire

1. [Connexion](#1-connexion)
2. [Workspaces](#2-workspaces)
3. [Documents](#3-documents)
4. [Types fonctionnels](#4-types-fonctionnels)
5. [Blocs de données](#5-blocs-de-données)
6. [Templates](#6-templates)
7. [Webhooks](#7-webhooks)
8. [Automates](#8-automates)
9. [Vault (secrets)](#9-vault-secrets)
10. [Authentification OIDC](#10-authentification-oidc)
11. [Documents publics](#11-documents-publics)
12. [Adresse publique de l'instance](#12-adresse-publique-de-linstance)

---

## 1. Connexion

### Compte local (admin bootstrap)

Saisir l'adresse email et le mot de passe configurés lors de l'installation. Ce compte est toujours disponible, même si l'authentification OIDC est activée — c'est le compte de secours.

### Connexion OIDC (Keycloak)

Si un administrateur a configuré OIDC, un bouton « Se connecter avec Keycloak » apparaît sur la page de login. Cliquer dessus redirige vers Keycloak. À la première connexion, le compte est créé automatiquement dans docflow.

---

## 2. Workspaces

Un workspace est un espace de travail isolé. Les documents, types, blocs et automates d'un workspace sont invisibles depuis un autre.

### Créer un workspace

Depuis la page d'accueil, cliquer sur **« Nouveau workspace »**, saisir un nom et un slug (identifiant URL, lettres minuscules et tirets uniquement).

### Mettre à jour mes templates

Quand la bibliothèque porte une version plus récente d'un template importé dans un de **vos** workspaces, le bouton **Mettre à jour mes templates (N)** apparaît en haut de la page. N est le nombre de mises à jour possibles, tous workspaces confondus. Seuls les workspaces dont vous êtes propriétaire sont concernés ; un workspace archivé est écarté.

1. Le bouton ouvre un aperçu, groupé par workspace : pour chaque template, le changement de version et ce qui serait fait. Rien n'est encore écrit.
2. Une mise à jour **Bloquée** dit pourquoi (par exemple un conflit de type). Elle ne sera pas lancée.
3. **Mettre à jour N templates** lance les seules mises à jour **Prêtes**. Le bilan dit, pour chacune : **Mise à jour**, **Ignorée** (la situation a changé depuis l'aperçu) ou **Échec**, avec la raison.

Les vues de liste suivent une règle prudente, sans question : une vue que vous avez modifiée dans un bloc est gardée, une vue que vous avez supprimée n'est pas remise. L'aperçu et le bilan les listent. Pour remplacer une vue gardée ou remettre une vue supprimée, ouvrez **Types fonctionnels** dans le workspace concerné et cliquez **Réappliquer** à côté du template : chaque vue fait alors l'objet d'une question (§ 6).

### Naviguer entre workspaces

La liste des workspaces apparaît sur la page d'accueil. Cliquer sur un workspace ouvre sa vue principale.

---

## 3. Documents

### Arborescence

La vue principale d'un workspace affiche l'arbre des documents dans le panneau de gauche. Les documents peuvent être imbriqués librement (un document peut avoir des sous-documents).

**Créer un document**

- Cliquer sur **« + »** à côté d'un document existant pour créer un enfant.
- Saisir le titre puis appuyer sur **Entrée** pour valider.

**Déplacer / réorganiser**

Utiliser le drag-and-drop dans l'arborescence pour changer la hiérarchie ou l'ordre.

### Éditeur de document

Cliquer sur un document ouvre l'éditeur. Il contient deux zones :

- **Zone de texte** (gauche) : contenu en Markdown. Syntaxe complète supportée (titres, listes, tableaux, liens, code, etc.).
- **Panneau de propriétés** (droite) : type fonctionnel, statut et propriétés personnalisées du document.

**Mode rédaction (plein écran)**

Cliquer sur l'icône de plein écran en haut à droite de l'éditeur pour masquer le panneau de propriétés et écrire sans distraction. Appuyer sur **Échap** pour quitter ce mode.

**Liens inter-documents**

Dans l'éditeur, saisir `[[` pour ouvrir le sélecteur de liens. Il permet de créer un lien Markdown vers n'importe quel document du workspace ou d'un autre workspace.

### Propriétés

Chaque document peut avoir un **type fonctionnel** (ex. Epic, Feature, Bug) qui définit un ensemble de propriétés. Depuis le panneau de droite :

- Sélectionner le type fonctionnel dans la liste déroulante.
- Remplir les propriétés qui apparaissent (texte, nombre, liste restreinte).
- Le **statut** est une propriété spéciale affichée en haut du panneau.

### Recherche

La barre de recherche en haut de l'arborescence permet de chercher des documents par titre dans le workspace courant.

---

## 4. Types fonctionnels

Accessible depuis **Types** dans la barre latérale.

Un type fonctionnel est un modèle de document (ex. Tâche, Epic, Décision). Il définit les propriétés disponibles sur les documents de ce type.

### Créer un type

Cliquer sur **« + Nouveau type »**, saisir un libellé et un slug. Le slug est l'identifiant stable (immuable une fois créé).

### Hiérarchie de types

Un type peut avoir un type parent (ex. Feature est un enfant d'Epic). Sélectionner le parent lors de la création ou de la modification.

### Propriétés d'un type

Sélectionner un type dans la liste pour voir et modifier ses propriétés.

**Ajouter une propriété**

Cliquer sur **« + Propriété »** et choisir :
- **Texte** : champ texte libre.
- **Entier** : nombre entier.
- **Liste restreinte** : l'utilisateur choisit parmi une liste de valeurs prédéfinies.

Pour une liste restreinte, cliquer sur la propriété pour ajouter les valeurs autorisées (chacune avec un slug stable, un libellé et un ordre).

**Statut**

Le statut d'un document est une propriété de type liste restreinte marquée comme « statut ». Cocher **« Utiliser comme statut »** lors de la création de la propriété.

### Contraintes de type

Une contrainte restreint les types de documents autorisés à l'intérieur d'un bloc de données. Se configure dans la section **Contraintes** du type.

---

## 5. Blocs de données

Accessible depuis **Blocs** dans la barre latérale.

Un bloc de données est un conteneur structuré de documents partageant tous le même type fonctionnel. Il est utile pour organiser des listes homogènes (backlog, registre de décisions, etc.).

### Créer un bloc

Cliquer sur **« + Nouveau bloc »**, saisir un nom. Optionnellement restreindre aux types autorisés.

### Ajouter des documents à un bloc

Ouvrir un bloc, cliquer sur **« + Document »**. Le document est créé avec le type imposé par le bloc.

### Exposition publique

Un bloc peut être exposé en lecture seule sans authentification. Activer **« Exposé publiquement »** sur le bloc pour obtenir une URL d'accès public.

### Vues de liste

Une vue de liste affiche le bloc autrement que la table par défaut : seulement certains types, sur plusieurs niveaux, avec les colonnes de votre choix. Par exemple les features avec, sous chacune, ses tâches et leur statut.

Au-dessus de la table, la ligne **Vues de liste** :

- cliquer une vue l'affiche à la place de la table ; **Vue par défaut** revient à la table habituelle ;
- **Modifier la vue** ouvre la vue pour la réécrire ;
- **+ Nouvelle vue de liste** crée une vue et l'ouvre.

Dans une vue :

- les colonnes se lisent de gauche à droite : case à cocher (si la vue a des filtres), type, colonnes à valeurs fixes comme le statut, titre, puis les autres colonnes ;
- cliquer un en-tête trie : croissant, puis décroissant, puis retour au tri par titre. Les objets sans valeur restent en bas. Les enfants restent sous leur parent ;
- le triangle devant un titre replie ou déplie ses enfants (tout est déplié à l'ouverture) ;
- une valeur se modifie en cliquant dessus, comme dans la table par défaut ;
- **Charger plus** affiche la suite.

Si la vue déclare des filtres, une rangée de tags s'affiche au-dessus de la grille pour chacun, par exemple « Feature · Statut » suivi de chaque statut possible. Cliquer un tag ne garde, pour ce type d'objet, que ceux qui ont cette valeur ; cliquer un deuxième tag du même filtre ajoute ses objets ; recliquer un tag le désactive. Les autres types d'objets ne sont pas touchés, et un parent dont tous les enfants sont masqués reste affiché. À l'ouverture d'une vue, aucun tag n'est actif.

**Changer une valeur sur plusieurs objets d'un coup.** Dans une vue qui a des filtres, chaque ligne a une case à cocher, et un bouton **Appliquer un tag** s'affiche au-dessus des tags.

1. Cochez les objets à modifier. Cocher un parent coche aussi ses enfants affichés (pas ceux masqués par un tag actif) ; le décocher les décoche. Cocher tous les enfants ne coche pas le parent.
2. Enfoncez **Appliquer un tag**. Les tags changent de rôle : ils ne filtrent plus, ils appliquent leur valeur (bordure pointillée).
3. Cliquez le tag voulu, par exemple « Tâche · Statut → Fait ». La valeur est appliquée à tous les objets cochés **de ce type**, en une seule opération ; les objets cochés d'un autre type ne changent pas.

À la fin, le bouton se relâche tout seul, pour qu'un clic suivant redevienne un filtre, et un message dit combien d'objets ont été modifiés et combien de cochés ont été laissés tels quels (déjà à la bonne valeur, ou d'un autre type). La vue affiche aussitôt les nouvelles valeurs. Si un objet ne peut pas être modifié, aucun ne l'est et le message dit lequel et pourquoi. Les cases restent cochées pour enchaîner une autre valeur ; **Tout décocher** les vide. Un objet coché puis masqué par un tag n'est jamais modifié.

L'adresse de la page contient la vue choisie : vous pouvez la partager. Si une vue cite un type ou une propriété qui n'existe plus, elle ne s'affiche pas : un message dit quoi corriger, avec deux boutons, **Revenir à la vue par défaut** et **Modifier la vue**.

---

## 6. Templates

Accessible depuis **Templates** dans la barre latérale (super-administrateurs).

Un template de structure est un kit prêt à l'emploi : des types fonctionnels avec leurs propriétés et, en option, des **vues de liste** à déposer dans les blocs de ces types. Il s'importe dans un workspace en une fois. Le détail est dans le guide des fonctionnalités, § 15.

La page a deux parties : **Installés** et **Galerie**.

> La bibliothèque de templates est commune à toute l'instance. Seul un administrateur peut installer, modifier ou supprimer un template, et utiliser la galerie. Un autre utilisateur qui ouvre la page voit la liste des templates installés, peut les télécharger et les exporter, mais pas la galerie ni les boutons d'envoi, de modification et de suppression. Importer un template dans un workspace reste ouvert à tous ceux qui ont accès à ce workspace.

### Installés

Liste des templates installés sur le serveur : version, types fournis, **vues de liste** citées, nombre de blocs qui les utilisent. Pour chaque template, des boutons-icônes (le nom s'affiche au survol) :

- **Télécharger le fichier** : le fichier source, `.zip` s'il cite des vues (le template et son dossier `<template>.views/`), `.yaml` seul sinon.
- **Exporter (JSON aplati)** : un instantané de la structure, héritage résolu, vues comprises. Ce fichier se lit, il ne se renvoie pas.
- **Modifier** : le YAML du template. Les fichiers de vues ne sont pas modifiés.
- **Supprimer** : refusé tant que des blocs utilisent ses types.

**Importer un fichier (.yaml, .zip)…** installe un nouveau template. Un template qui cite des vues s'envoie en `.zip`. Un fichier de vue que le template ne cite pas est ignoré et signalé. Un template déjà installé sous le même slug est refusé.

### Galerie

Une galerie est une URL qui sert `toc.txt` et les fichiers des templates. **Installer** copie un template et ses vues dans la bibliothèque. **Mettre à jour** montre d'abord ce qui change : types et propriétés ajoutés, vues ajoutées, modifiées ou retirées. Une vue retirée du template reste dans les blocs où elle a été déposée. La galerie ne touche à aucun workspace.

### Importer un template dans un workspace

Depuis **Types fonctionnels**, bouton **Importer un template**, puis choisir le template (ses vues de liste sont affichées). L'import ajoute les types et propriétés manquants, sans rien supprimer, et dépose les vues du template dans les blocs de ses types. Une vue arrive dans l'espace **Vues de liste** du bloc, comme une vue créée à la main.

Quand une vue déjà déposée a changé, l'import pose une question par bloc et par vue avant d'écrire :

- vue différente (modifiée dans le bloc ou changée dans le template) : **Écraser par la version du template** ou **Garder la vue du bloc** ;
- vue supprimée du bloc : **Remettre la vue** ou **Ne pas la remettre**.

Rien n'est coché d'avance et **Importer avec ces réponses** reste grisé tant qu'une question n'a pas de réponse. **Annuler** n'importe rien. Si la situation change pendant que la fenêtre est ouverte (vue modifiée ou supprimée ailleurs, nouveau bloc) au point de poser une question nouvelle ou de rendre une réponse caduque, rien n'est importé : la fenêtre se rouvre avec les questions à jour, le message « La situation a changé depuis l'analyse », et garde les réponses aux questions qui se posent encore. Une vue créée à la main n'est jamais touchée.

À côté de chaque groupe de types issus d'un template, **Mettre à jour** apparaît quand la bibliothèque a une version plus récente, et **Réappliquer** quand le workspace a déjà la même version : utile pour retrouver une vue modifiée ou supprimée. Les deux suivent le même parcours de questions.

Un bloc créé ensuite reçoit les vues du template de son type qui le concernent.

---

## 7. Webhooks

Accessible depuis **Webhooks** dans la barre latérale.

Les webhooks permettent d'envoyer une requête HTTP vers une URL externe à chaque modification de document dans le workspace.

### Créer un webhook

Cliquer sur **« + Webhook »** :
- **URL** : endpoint de destination.
- **Actif** : activer/désactiver sans supprimer.
- **Headers** : ajouter des headers HTTP (ex. `Authorization`). La valeur peut être saisie en clair ou référencer un secret Harpocrate sous la forme `${vault://wallet:/chemin}`.

### Événements

Un webhook se déclenche sur les événements de modification de documents (création, mise à jour de contenu ou de propriétés).

---

## 8. Automates

Accessible depuis **Automates** (icône ⚡) dans la barre latérale.

Les automates permettent d'appeler une API externe automatiquement lorsqu'un document est créé ou modifié. La page est divisée en deux sections : **Contrats** et **Automates**.

### Contrats OpenAPI

Un contrat est une spécification OpenAPI importée qui décrit une API externe. Il permet à docflow de proposer les opérations disponibles lors de la configuration d'un automate.

**Importer un contrat**

Deux méthodes :
- **Par URL** : saisir l'URL du fichier OpenAPI (JSON ou YAML), cliquer sur **Importer**.
- **Par collage** : coller directement le JSON de la spec, cliquer sur **Importer**.

**Actualiser un contrat**

Cliquer sur **Actualiser** pour re-télécharger la spec depuis son URL d'origine.

### Créer un automate

Cliquer sur **« + Automate »** :

| Champ | Description |
|---|---|
| **Libellé** | Nom de l'automate |
| **Actif** | Activer/désactiver l'automate |
| **À la création** | Se déclenche lors de la création d'un document |
| **À la modification** | Se déclenche lors de la modification d'un document |
| **Délai débounce** | Attendre N minutes après la dernière modification avant d'exécuter (évite les appels répétés lors d'une rédaction active). Un « Push events » ne compte pas comme une modification : il ne relance pas le délai |
| **Contrat OpenAPI** | Optionnel — sélectionner un contrat pour parcourir ses opérations |
| **Opération** | Optionnel — sélectionner une opération pour pré-remplir méthode et corps |
| **URL** | URL complète de l'endpoint |
| **Méthode** | GET / POST / PUT / PATCH / DELETE |
| **Corps (JSON)** | Corps de la requête en JSON avec variables substituables |
| **Headers** | Headers HTTP additionnels (valeur en clair ou `${vault://…}`) |

**Variables disponibles dans le corps**

Cliquer sur les boutons de variable pour les insérer dans le JSON :

- `{id_document}` — identifiant UUID du document
- `{title}` — titre du document
- `{content}` — contenu Markdown du document

Les valeurs sont automatiquement échappées pour produire un JSON valide.

### Historique des exécutions

Cliquer sur le nom d'un automate pour voir son historique d'exécutions : document concerné, version, statut (`pending` / `ok` / `failed`), date.

**Rejouer une exécution**

Pour une exécution en échec, cliquer sur **Rejouer** pour la relancer immédiatement.

---

## 9. Vault (secrets)

Accessible depuis **Vault** dans la barre latérale.

Le vault permet de stocker des secrets (tokens API, mots de passe) de façon sécurisée, utilisables dans les headers de webhooks et d'automates.

### Wallets Harpocrate

Un wallet est une connexion à un vault Harpocrate distant. Configurer :
- **Nom** : identifiant du wallet (utilisé dans `${vault://nom:/…}`)
- **URL Harpocrate** : URL du service
- **Token API** : token Bearer (`hrpv_…`) pour s'authentifier

Les tokens sont chiffrés en base de données (clé `ENCRYPTION_KEY`).

### Secrets locaux

Les secrets locaux sont des paires clé/valeur stockées chiffrées en base. Ils peuvent être référencés par leur chemin dans les headers de webhook ou d'automate sous la forme `${vault://wallet:/chemin}`.

---

## 10. Authentification OIDC

Accessible depuis **OIDC** dans la barre latérale (admin uniquement).

Configurer l'authentification déléguée à Keycloak :

| Champ | Valeur |
|---|---|
| **Issuer URL** | URL du realm Keycloak (ex. `https://security.yoops.org/realms/yoops`) |
| **Client ID** | Identifiant du client déclaré dans Keycloak (ex. `docflow`) |
| **Client secret** | Secret du client — peut être saisi en clair ou sous forme `${vault://…}` |

Une fois configuré, le bouton OIDC apparaît sur la page de login. Les utilisateurs Keycloak sont créés automatiquement à la première connexion.

> Le compte admin bootstrap reste toujours actif, même avec OIDC configuré.

---

## 11. Documents publics

Un document ou un bloc peut être exposé en lecture seule sans authentification.

**Activer l'exposition**

Dans l'éditeur de document ou la vue d'un bloc, activer **« Exposé publiquement »**. Une URL publique est alors disponible, accessible sans connexion.

L'URL publique suit le format :
```
https://<domaine>/public/documents/<id>
https://<domaine>/public/blocks/<id>
```

---

## 12. Adresse publique de l'instance

Accessible depuis **Adresse publique** dans la barre latérale (superadmin uniquement).

Cette adresse sert aux liens que docflow envoie au dehors : automates, artefacts, retour Vault, OAuth MCP, contrat OpenAPI. À régler dès l'installation : sans elle, les automates peuvent envoyer un lien vide.

- La page montre l'**adresse utilisée** et son **origine**.
- Le champ propose l'adresse du navigateur ; **Enregistrer** l'applique aussitôt, sans redémarrage.
- Enregistrer une adresse **différente de celle du navigateur**, ou **Effacer** le réglage, demande une confirmation.
- Si `PUBLIC_BASE_URL` est posé dans le fichier `.env`, il est prioritaire : le champ passe en lecture seule.
