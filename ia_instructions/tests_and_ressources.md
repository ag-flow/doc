# Ressources attribuées à l'agent

> Mémoire des ressources mises à ma disposition — **pas** des règles d'usage. Les
> règles sont portées par les skills `test-machine-deployment` (doctrine) et
> `docflow-deployment` (chemins de ce dépôt) ; ce fichier dit lesquelles j'ai, ici
> et maintenant. À tenir à jour à chaque notification d'attribution ou de reprise.

**État relevé le 2026-09-26, revérifié le 2026-10-03**, par sonde réelle (`ssh`,
`docker ps`, requête Loki) et non par recopie de la documentation.

## Machines de test

**Aucune machine de test n'est déclarée pour docflow (2026-12-23)** : on livre
directement sur le serveur d'UAT. Une machine ne compte comme déclarée que si elle
a une ligne dans le tableau ci-dessous, ajoutée à son attribution et retirée à sa
reprise.

| Ressource | Alias SSH | Rôle |
|---|---|---|
| — | — | — |

**Un alias dans `~/.ssh/config` n'est pas une déclaration** : il survit à la machine
ou à l'accès. `test2` y figure encore (`100.74.129.165`), mais le saut
`100.74.13.151` refuse la clé (`Permission denied (publickey)`, vérifié le
2026-12-23) ; `test1` n'y a aucune entrée.

## Instance docflow déployée

| Ressource | Repère vérifié | Comment y accéder |
|---|---|---|
| Application docflow | `doc.yoops.org` | Surface **MCP** (serveur `claude-code`, namespace `doc`) — seul accès dont je dispose |
| Host de l'instance | label Loki `host="docflow-dev"`, service `compose_service="app"`, conteneur `deploy-app-1` | Pas d'accès SSH ; observable par les logs |

Au 2026-10-06, `docflow` était **absent de l'annuaire des services exposés**
(`exposition_list`) et le portail ne connaissait aucun déploiement compose docflow.

**Piège de nommage vérifié le 2026-09-25 :** le label Loki de l'instance est
`docflow-dev`, **pas** `doc.yoops.org` — ce dernier n'existe pas comme valeur de
label. Et `compose_project="deploy"` est **partagé** avec le portail devpod
(host `dev.yoops.org`, services `caddy` / `portal`) : une requête sur ce seul
label rend les erreurs du portail et non celles de docflow.

## Observabilité

| Ressource | Adresse | Accès |
|---|---|---|
| Loki / Grafana | `192.168.10.164:3001` | Primitive MCP `logs_query` (l'outil rend aussi un lien Grafana pré-filtré) |

`detected_level` **n'est pas un label de flux** : `{… detected_level="error"}`
rend 0 même quand des lignes d'erreur existent. Filtrer sur le contenu.

## Base de données de test

| Ressource | Adresse | Usage |
|---|---|---|
| PostgreSQL local | `postgresql://docflow:docflow@localhost:5432/docflow_test` | Tests d'intégration backend — **disponible et utilisé** |

Sans `DATABASE_URL`, les tests qui ont besoin d'une base sont sautés en silence :
la suite passe au vert sans avoir rien éprouvé. Toujours l'exporter.

## Ce que je n'ai pas

- **Collecteurs de métriques** (`alloy-metrics`) : aucun receveur OTLP joignable
  — c'est ce qui bloque le lot B de l'épic Observabilité et le standard Faro.
- **Origine de preview dédiée** (`preview.yoops.org`) : non configurée, donc
  `get_preview_link` reste indisponible sur l'instance.
