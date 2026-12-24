from __future__ import annotations

import json
import uuid
from collections.abc import Sequence

import asyncpg
import structlog
from mcp.server import Server
from mcp.types import CallToolResult, ImageContent, TextContent, Tool

from docflow.apikeys.authz import allowed_workspace_slugs, scope_allows
from docflow.config.settings import Settings
from docflow.mcp import artifact_tools, calllog, dataset_tools, errors, template_update_tools
from docflow.mcp.arguments import unknown_argument_error
from docflow.mcp.coerce import as_bool
from docflow.mcp.session import acting_identity, current_session, require_identity
from docflow.templates.list_view_schemas import (
    DECISIONS_JSON_SCHEMA,
    REQUIRE_DECISIONS_JSON_SCHEMA,
)
from docflow.workspaces.access import accessible_workspace_slugs, user_can_access_workspace

# Les templates se lisent par `templates.catalog` (dossier, vues de liste) : aucune
# constante de répertoire propre ici, pour que REST et MCP lisent la même chose.

log = structlog.get_logger(__name__)

# Sentinelle : distingue « payload non fourni » de « payload vaut None », None
# étant une valeur légitime (réponse non-JSON).
_UNSET: object = object()

# Pool + settings injectés au démarrage par configure()
_pool: asyncpg.Pool | None = None
_settings: Settings | None = None

_require_identity = require_identity


_TOOLS: list[Tool] = [
    Tool(
        name="list_workspaces",
        description=(
            "Retourne la liste de tous les workspaces docflow. "
            "Chaque entrée contient : slug (clé stable à passer aux autres outils), "
            "label (nom affiché), description. "
            "Lecture seule — aucun effet de bord."
        ),
        inputSchema={"type": "object", "properties": {}, "required": []},
    ),
    Tool(
        name="list_types",
        description=(
            "Retourne les types fonctionnels d'un workspace (ex. epic, feature, story). "
            "Chaque type a un slug stable, un label et un éventuel parent_slug "
            "(hiérarchie). "
            "Utiliser les slugs retournés pour typer un document lors de "
            "create_document. "
            "Lecture seule — aucun effet de bord."
        ),
        inputSchema={
            "type": "object",
            "properties": {
                "workspace_slug": {
                    "type": "string",
                    "description": "Slug du workspace (issu de list_workspaces)",
                },
            },
            "required": ["workspace_slug"],
        },
    ),
    Tool(
        name="list_documents",
        description=(
            "Retourne tous les documents d'un workspace (tous blocs confondus). "
            "Chaque entrée contient : id (UUID — clé à passer à get_document, "
            "update_document et set_property_value), title, "
            "functional_type_slug (peut être null). "
            "Liste non paginée : sur un grand workspace, privilégier une recherche "
            "ciblée. "
            "Lecture seule — aucun effet de bord."
        ),
        inputSchema={
            "type": "object",
            "properties": {
                "workspace_slug": {"type": "string", "description": "Slug du workspace"},
            },
            "required": ["workspace_slug"],
        },
    ),
    Tool(
        name="get_document",
        description=(
            "Lit le contenu complet d'un document : id, title, contenu (markdown "
            "brut), functional_type_slug, ET 'version' (numéro de révision courant) "
            "avec 'is_current'. La 'version' retournée est l'identifiant à fournir à "
            "update_document (concurrence optimiste). "
            "Paramètre optionnel 'version' : lire une révision antérieure précise "
            "(le contenu et le titre tels qu'ils étaient) — SEULS le titre et le "
            "contenu sont versionnés ; functional_type_slug et les propriétés "
            "reflètent toujours l'état courant. La lecture d'une version est sans "
            "effet de bord (aucune restauration). Une version inexistante retourne "
            "{error_code:'version_not_found'} avec error_detail{available_min, "
            "available_max}. "
            "Ajoute 'warnings' (liste) lorsque des propriétés obligatoires du type "
            "sont non renseignées : les renseigner avec set_property_value. "
            "Retourne {error: ...} si le document n'existe pas ou n'appartient pas "
            "au workspace indiqué. "
            "Lecture seule — aucun effet de bord."
        ),
        inputSchema={
            "type": "object",
            "properties": {
                "workspace_slug": {"type": "string", "description": "Slug du workspace"},
                "doc_id": {
                    "type": "string",
                    "format": "uuid",
                    "description": "UUID du document (champ id de list_documents)",
                },
                "version": {
                    "type": "integer",
                    "description": (
                        "Numéro de révision à lire (optionnel) ; omis = révision "
                        "courante. Seuls titre et contenu sont restitués à cette version."
                    ),
                },
            },
            "required": ["workspace_slug", "doc_id"],
        },
    ),
    Tool(
        name="create_document",
        description=(
            "Crée un document dans un bloc et le persiste immédiatement en base. "
            "ÉCRITURE : le document est visible dans l'interface et via "
            "list_documents dès la réponse. "
            "block_slug est requis : utiliser list_blocks (REST) ou lire la réponse "
            "de create_block pour obtenir le slug. "
            "Retourne l'id (UUID), le title et la 'version' initiale du document créé "
            "(version directement utilisable comme expected_version d'un update_document). "
            "functional_type_slug est REQUIS et doit être autorisé à la position visée "
            "(à la racine du bloc : le type du bloc ; sous un parent : un type fils du "
            "sien). Un appel sans lui est refusé, avec la liste des types admissibles. "
            "contenu est du markdown libre, optionnel. "
            "Le markdown peut inclure des composants d'affichage rendus par l'éditeur "
            "(fences CommonMark) : ```df-timeline (une étape par ligne « titre | "
            "description », jamais de numéro), ```df-chart (« libellé | valeur », "
            "attributs type=pie|donut|bar|line, format=count|percent, "
            'source="dataset://<uuid>"), ```df-conversation (« Interlocuteur | '
            "message », ou transcript/WebVTT collé tel quel), ```df-display "
            "(composition libre A2UI simplifié : tableau JSON plat "
            "[{id, component, children, ...props}], catalogue Row/Column/Card/List/"
            "Divider/Text/Image/Icon/Badge/Chip/ProgressBar, variants "
            "neutral|accent|alert) et ```mermaid (graphes). Attributs de fence entre "
            "guillemets doubles. Un artefact non-image (pdf, audio, archive…) se "
            "pose en puce téléchargeable avec `[libellé](artifact://<uuid>)` SEUL "
            "sur sa ligne (libellé vide = nom de fichier) ; une image reste "
            "`![nom](url)`. Grammaire détaillée : article « Composants "
            "d'affichage — grammaire (pour agents) » du bloc Documentation. "
        ),
        inputSchema={
            "type": "object",
            "properties": {
                "workspace_slug": {"type": "string", "description": "Slug du workspace cible"},
                "block_slug": {
                    "type": "string",
                    "description": "Slug du bloc qui contiendra le document (requis)",
                },
                "title": {"type": "string", "description": "Titre du document (non vide)"},
                "contenu": {
                    "type": "string",
                    "description": "Corps du document en markdown (optionnel)",
                },
                "functional_type_slug": {
                    "type": "string",
                    "description": (
                        "Type fonctionnel du document (REQUIS) — doit exister dans le "
                        "workspace et être autorisé à la position visée"
                    ),
                },
                "content_type": {
                    "type": "string",
                    "description": (
                        "Type de CONTENU du corps, c'est-à-dire sa grammaire — à ne pas "
                        "confondre avec functional_type_slug, qui dit ce que le document "
                        "représente métier. Optionnel, défaut 'md' (markdown). "
                        "'table-schema' = modèle de données (voir l'article « 5.8 Grammaire "
                        "table-schema » du bloc Documentation). Positionnable UNIQUEMENT à la "
                        "création : changer la grammaire d'un document existant est une "
                        "opération à part. Un contenu qui ne respecte pas la grammaire du type "
                        "demandé est REFUSÉ (content_unparseable / content_invalid)."
                    ),
                },
                "parent_id": {
                    "type": "string",
                    "format": "uuid",
                    "description": (
                        "UUID du document parent (optionnel, même bloc) ; omis = racine du bloc"
                    ),
                },
                "properties": {
                    "type": "object",
                    "additionalProperties": {"type": "string"},
                    "description": (
                        "Valeurs initiales de propriétés : slug → valeur (pour une "
                        "restricted_list, slug de la valeur autorisée). REQUIS pour "
                        "toute propriété obligatoire sans valeur par défaut : la "
                        "création est refusée (422) sinon, avec la liste des slugs "
                        "manquants. Une propriété de type 'date' accepte une date "
                        "'YYYY-MM-DD' OU un instant ISO / timestamp (ex. "
                        "'2026-07-30 08:39:09.93267') — seule la partie jour est "
                        "conservée. Les propriétés à comportement automatique "
                        "(auto_now...) sont gérées par le serveur et refusées ici."
                    ),
                },
            },
            "required": ["workspace_slug", "block_slug", "title", "functional_type_slug"],
        },
    ),
    Tool(
        name="update_document",
        description=(
            "Modifie le titre et/ou le contenu markdown d'un document existant. "
            "ÉCRITURE : mise à jour versionnée et permanente, visible immédiatement. "
            "Au moins un des deux champs (title ou contenu) doit être fourni, "
            "sinon erreur. Retourne 'version' (nouvelle révision) en cas de succès. "
            "CONCURRENCE OPTIMISTE — 'expected_version' est OBLIGATOIRE : c'est le "
            "numéro de révision sur lequel s'appuie l'écriture, obtenu via "
            "get_document ('version') ou le retour d'un update/create précédent. Si "
            "la version a changé entre-temps, l'écriture est REFUSÉE (aucun "
            "écrasement) et retourne {error_code:'version_conflict'} avec "
            "error_detail{version, title, contenu} portant l'état courant. Boucle "
            "attendue côté client : relire (ou lire l'état du conflit) → réappliquer "
            "ses modifications → réécrire avec la version courante. Un appel sans "
            "expected_version est refusé ({error_code:'version_required'}) — mais "
            "seulement si title ou contenu est fourni. "
            "PEUT AUSSI poser le type FONCTIONNEL (functional_type_slug) : ce n'est "
            "pas du contenu, donc aucune version attendue n'est requise pour lui "
            "seul, et le poser ne crée pas de révision. Le type doit être autorisé "
            "à la position du document (à la racine du bloc : le type du bloc ; "
            "sous un parent : un type fils du sien), sinon 422. "
            "Ne touche pas aux valeurs de propriétés (utiliser set_property_value). "
            "Le markdown peut inclure des composants d'affichage rendus par l'éditeur "
            "(fences CommonMark) : ```df-timeline (une étape par ligne « titre | "
            "description », jamais de numéro), ```df-chart (« libellé | valeur », "
            "attributs type=pie|donut|bar|line, format=count|percent, "
            'source="dataset://<uuid>"), ```df-conversation (« Interlocuteur | '
            "message », ou transcript/WebVTT collé tel quel), ```df-display "
            "(composition libre A2UI simplifié : tableau JSON plat "
            "[{id, component, children, ...props}], catalogue Row/Column/Card/List/"
            "Divider/Text/Image/Icon/Badge/Chip/ProgressBar, variants "
            "neutral|accent|alert) et ```mermaid (graphes). Attributs de fence entre "
            "guillemets doubles. Un artefact non-image (pdf, audio, archive…) se "
            "pose en puce téléchargeable avec `[libellé](artifact://<uuid>)` SEUL "
            "sur sa ligne (libellé vide = nom de fichier) ; une image reste "
            "`![nom](url)`. Grammaire détaillée : article « Composants "
            "d'affichage — grammaire (pour agents) » du bloc Documentation. "
            "Retourne {error: ...} si le document est introuvable dans le workspace."
        ),
        inputSchema={
            "type": "object",
            "properties": {
                "workspace_slug": {"type": "string", "description": "Slug du workspace"},
                "doc_id": {
                    "type": "string",
                    "format": "uuid",
                    "description": "UUID du document à modifier",
                },
                "title": {"type": "string", "description": "Nouveau titre (omis = inchangé)"},
                "contenu": {
                    "type": "string",
                    "description": "Nouveau contenu markdown (omis = inchangé)",
                },
                "functional_type_slug": {
                    "type": "string",
                    "description": (
                        "Type FONCTIONNEL à poser (ce que le document représente "
                        "métier). Doit exister dans le workspace ET être autorisé à "
                        "la position du document. Ne crée pas de révision."
                    ),
                },
                "expected_version": {
                    "type": "integer",
                    "description": (
                        "Numéro de révision présumé courant (champ 'version' de "
                        "get_document ou retour d'un update/create). Refus si périmé, "
                        "sans écrasement. OBLIGATOIRE dès que title ou contenu est "
                        "fourni ; inutile pour poser le seul functional_type_slug."
                    ),
                },
            },
            "required": ["workspace_slug", "doc_id"],
        },
    ),
    Tool(
        name="set_document_parent",
        description=(
            "Déplace un document dans l'arborescence : définit son parent "
            "(parent_id d'un document du même bloc) ou le remonte à la racine "
            "du bloc (parent_id omis ou null). "
            "ÉCRITURE : mise à jour immédiate, sans bump de version. "
            "Contrainte de position : à la racine, le type du document doit être "
            "celui du bloc ; sous un parent, un fils direct du type du parent. "
            "Si le déplacement invalide le type actuel, l'appel échoue (422) — "
            "re-appeler en précisant functional_type_slug (nouveau type valide à "
            "la position cible) : reparentage + retypage sont alors atomiques. "
            "Les cycles sont refusés (un document ne peut devenir enfant de sa "
            "propre descendance)."
        ),
        inputSchema={
            "type": "object",
            "properties": {
                "workspace_slug": {"type": "string", "description": "Slug du workspace"},
                "doc_id": {
                    "type": "string",
                    "format": "uuid",
                    "description": "UUID du document à déplacer",
                },
                "parent_id": {
                    "type": ["string", "null"],
                    "format": "uuid",
                    "description": (
                        "UUID du nouveau document parent (même bloc) ; "
                        "omis ou null = racine du bloc"
                    ),
                },
                "functional_type_slug": {
                    "type": "string",
                    "description": (
                        "Nouveau type fonctionnel à appliquer dans le même mouvement "
                        "(requis si le type actuel n'est pas valide à la position cible)"
                    ),
                },
            },
            "required": ["workspace_slug", "doc_id"],
        },
    ),
    Tool(
        name="delete_document",
        description=(
            "Supprime définitivement un document. "
            "SUPPRESSION EN CASCADE : tous les documents descendants (enfants, "
            "petits-enfants, etc.) sont supprimés avec lui, ainsi que leurs valeurs "
            "de propriétés, commentaires, réactions et références sortantes vers "
            "d'autres documents. Cette cascade est irréversible. "
            "Ne supprime ni le bloc contenant le document, ni les autres documents "
            "du même bloc. "
            "GARDE : si le document a au moins un descendant, l'appel est refusé "
            "(erreur avec dependents = nombre de documents qui seraient perdus) "
            "tant que confirm=true n'est pas fourni ; relire cette valeur avant de "
            "confirmer. Un document sans descendant se supprime sans confirm. "
            "Retourne {deleted: true, id, title, type} du document supprimé "
            "(instantané capturé avant suppression) en cas de succès."
        ),
        inputSchema={
            "type": "object",
            "properties": {
                "workspace_slug": {"type": "string", "description": "Slug du workspace"},
                "doc_id": {
                    "type": "string",
                    "format": "uuid",
                    "description": "UUID du document à supprimer",
                },
                "confirm": {
                    "type": ["boolean", "string"],
                    "description": (
                        "true pour confirmer la suppression en cascade quand le "
                        "document a des descendants (défaut false ; cf. dependents "
                        "dans la réponse d'erreur pour connaître le nombre concerné)"
                    ),
                    "default": False,
                },
            },
            "required": ["workspace_slug", "doc_id"],
        },
    ),
    Tool(
        name="workspace_exists",
        description=(
            "Vérifie si un workspace existe (par son slug). "
            "Ne lève jamais d'erreur si le slug est absent — retourne "
            "{exists: false}. Un workspace archivé compte comme existant "
            "(exists=true) ; utiliser list_workspaces pour distinguer les "
            "workspaces actifs des archivés. "
            "Lecture seule — aucun effet de bord."
        ),
        inputSchema={
            "type": "object",
            "properties": {
                "workspace_slug": {
                    "type": "string",
                    "description": "Slug du workspace à vérifier",
                },
            },
            "required": ["workspace_slug"],
        },
    ),
    Tool(
        name="block_exists",
        description=(
            "Vérifie si un bloc existe (par son slug) dans un workspace. "
            "Ne lève jamais d'erreur si le workspace ou le bloc est absent — "
            "retourne {exists: false} dans les deux cas. "
            "Lecture seule — aucun effet de bord."
        ),
        inputSchema={
            "type": "object",
            "properties": {
                "workspace_slug": {"type": "string", "description": "Slug du workspace"},
                "block_slug": {"type": "string", "description": "Slug du bloc à vérifier"},
            },
            "required": ["workspace_slug", "block_slug"],
        },
    ),
    Tool(
        name="get_block_type",
        description=(
            "Retourne le type fonctionnel d'un bloc (functional_type_slug, "
            "functional_type_label), identifié par son slug dans un workspace. "
            "Retourne {error: ...} si le workspace ou le bloc est introuvable "
            "(utiliser block_exists pour vérifier au préalable sans provoquer "
            "d'erreur). "
            "Lecture seule — aucun effet de bord."
        ),
        inputSchema={
            "type": "object",
            "properties": {
                "workspace_slug": {"type": "string", "description": "Slug du workspace"},
                "block_slug": {"type": "string", "description": "Slug du bloc"},
            },
            "required": ["workspace_slug", "block_slug"],
        },
    ),
    Tool(
        name="list_property_values",
        description=(
            "Retourne toutes les propriétés du type fonctionnel du document avec "
            "leur valeur actuelle (null si non renseignée). "
            "Chaque entrée contient : prop_slug, label, type "
            "(text | int | restricted_list), required (bool — obligatoire), "
            "value (texte brut pour text/int), "
            "allowed_value_slug + allowed_value_label (valeur COURANTE, pour restricted_list). "
            "Pour une restricted_list, l'entrée porte aussi allowed_values : la liste "
            "COMPLÈTE des options possibles [{slug, label}] (le jeu de valeurs varie par "
            "type fonctionnel) — utiliser ces slugs pour poser une valeur sans deviner. "
            "Une entrée required=true avec value et allowed_value_slug null est "
            "une valeur obligatoire manquante : la renseigner avec set_property_value. "
            "version = version de la VALEUR (0 si jamais renseignée), à repasser telle "
            "quelle en expected_version de set_property_value. "
            "Utiliser prop_slug + un slug de allowed_values avec set_property_value "
            "pour écrire une valeur. "
            "Lecture seule — aucun effet de bord."
        ),
        inputSchema={
            "type": "object",
            "properties": {
                "workspace_slug": {"type": "string", "description": "Slug du workspace"},
                "doc_id": {"type": "string", "format": "uuid", "description": "UUID du document"},
            },
            "required": ["workspace_slug", "doc_id"],
        },
    ),
    Tool(
        name="get_property_value",
        description=(
            "Lit la valeur actuelle d'une seule propriété d'un document. "
            "Retourne : prop_slug, label, type (text | int | restricted_list), "
            "required (bool — obligatoire), value (texte brut pour text/int, null si vide), "
            "allowed_value_slug + allowed_value_label (pour restricted_list, null si vide), "
            "version (de la VALEUR, 0 si jamais renseignée ; à repasser telle quelle en "
            "expected_version de set_property_value). "
            "Préférer list_property_values pour lire toutes les propriétés d'un coup ; "
            "utiliser cet outil quand seule une propriété précise est nécessaire. "
            "Retourne {error: ...} si le document ou la propriété est introuvable. "
            "Lecture seule — aucun effet de bord."
        ),
        inputSchema={
            "type": "object",
            "properties": {
                "workspace_slug": {"type": "string", "description": "Slug du workspace"},
                "doc_id": {"type": "string", "format": "uuid", "description": "UUID du document"},
                "prop_slug": {
                    "type": "string",
                    "description": "Slug de la propriété à lire (issu de list_property_values)",
                },
            },
            "required": ["workspace_slug", "doc_id", "prop_slug"],
        },
    ),
    Tool(
        name="set_property_value",
        description=(
            "Écrit (crée ou remplace) la valeur d'une propriété sur un document. "
            "ÉCRITURE : upsert permanent en base, visible immédiatement dans "
            "l'interface. "
            "Règle d'exclusivité selon le type de propriété : "
            "- text ou int → fournir value (chaîne), omettre allowed_value_slug ; "
            "- restricted_list → fournir allowed_value_slug (slug de la valeur "
            "autorisée, issu de list_property_values), omettre value. "
            "Fournir les deux champs ou aucun déclenche une erreur de validation. "
            "CONCURRENCE OPTIMISTE : expected_version est toujours comparée à la "
            "version courante de la valeur, champ 'version' de list_property_values "
            "ou get_property_value ; si elle diffère, rien n'est écrit. "
            "Retourne {updated: true, prop_slug} en cas de succès."
        ),
        inputSchema={
            "type": "object",
            "properties": {
                "workspace_slug": {"type": "string", "description": "Slug du workspace"},
                "doc_id": {"type": "string", "format": "uuid", "description": "UUID du document"},
                "prop_slug": {
                    "type": "string",
                    "description": "Slug de la propriété (issu de list_property_values)",
                },
                "value": {
                    "type": "string",
                    "description": (
                        "Valeur brute — pour propriétés text / int / date / url / "
                        "float / bool (omettre pour restricted_list). Une propriété "
                        "'date' accepte 'YYYY-MM-DD' ou un instant ISO / timestamp "
                        "(ex. '2026-07-30 08:39:09.93267') dont seule la date est gardée."
                    ),
                },
                "allowed_value_slug": {
                    "type": "string",
                    "description": (
                        "Slug de la valeur autorisée — pour propriétés restricted_list uniquement"
                    ),
                },
                "expected_version": {
                    "type": "integer",
                    "description": (
                        "Version attendue de la VALEUR de propriété — TOUJOURS comparée, "
                        "jamais désactivée. 0 (le défaut) signifie « aucune valeur ne doit "
                        "encore exister » : c'est donc la plus stricte des valeurs, et "
                        "écraser une valeur déjà renseignée EXIGE sa version courante. "
                        "Cette version n'est pas celle du document : la lire dans le "
                        "champ 'version' de list_property_values ou get_property_value ; "
                        "en cas de refus, elle est aussi dans error_detail.version"
                    ),
                    "default": 0,
                },
            },
            "required": ["workspace_slug", "doc_id", "prop_slug"],
        },
    ),
    Tool(
        name="list_templates",
        description=(
            "Retourne la liste des modèles (templates) globaux installés sur le serveur. "
            "Chaque entrée contient : template (slug stable), label, version, "
            "type_slugs (liste des types fonctionnels définis par le template), "
            "list_views (slugs des vues de liste que le template dépose à l'import). "
            "Utiliser template_slug avec import_template ou create_block pour "
            "appliquer un modèle dans un workspace. "
            "Lecture seule — aucun effet de bord."
        ),
        inputSchema={"type": "object", "properties": {}, "required": []},
    ),
    Tool(
        name="export_template",
        description=(
            "Exporte la structure APLATIE d'un template global (héritage résolu) : "
            "chaque type concret porte toutes ses propriétés directement, avec son "
            "parent hiérarchique. Retourne {template, label, version, requires, "
            "list_views, views, functional_types} où chaque type liste slug, label, "
            "parent et properties (slug, label, type, required, default, "
            "allowed_values...) ; views = {slug_de_vue: YAML de la vue} pour chaque "
            "vue de list_views. Erreur invalid (error_detail.file) si une vue citée "
            "manque ou est invalide. "
            "Miroir de l'export REST — utile pour analyser un modèle ou le "
            "réintégrer dans un repo source (la reconstruction de l'héritage reste "
            "un travail d'interprétation). "
            "Lecture seule — aucun effet de bord."
        ),
        inputSchema={
            "type": "object",
            "properties": {
                "template_slug": {
                    "type": "string",
                    "description": "Slug du template (issu de list_templates)",
                },
            },
            "required": ["template_slug"],
        },
    ),
    Tool(
        name="get_template_yaml",
        description=(
            "Retourne la définition YAML SOURCE d'un template global — le modèle "
            "natif, héritage NON résolu (types abstract, inherit, parent tels "
            "quels). Complément de export_template (qui, lui, aplatit l'héritage). "
            "Retourne {template, yaml_content, views} : views = {slug_de_vue: YAML de "
            "la vue} pour chaque vue citée par list_views présente dans la "
            "bibliothèque (fichiers <template>.views/<vue>.yaml). "
            "Lecture seule — aucun effet de bord."
        ),
        inputSchema={
            "type": "object",
            "properties": {
                "template_slug": {
                    "type": "string",
                    "description": "Slug du template (issu de list_templates)",
                },
            },
            "required": ["template_slug"],
        },
    ),
    Tool(
        name="create_workspace",
        description=(
            "Crée un nouveau workspace docflow et le persiste immédiatement. "
            "ÉCRITURE : le workspace est visible dans l'interface dès la réponse. "
            "slug doit être unique, en minuscules, chiffres et tirets uniquement "
            "(ex. 'mon-projet-2024'). "
            "label est le nom affiché (libre). "
            "description est optionnelle. "
            "Retourne le slug, le label et le workspace_technical_key créés. "
            "Erreur 409 si le slug est déjà pris."
        ),
        inputSchema={
            "type": "object",
            "properties": {
                "slug": {
                    "type": "string",
                    "description": "Identifiant unique du workspace (minuscules, tirets)",
                },
                "label": {
                    "type": "string",
                    "description": "Nom affiché du workspace",
                },
                "description": {
                    "type": "string",
                    "description": "Description optionnelle du workspace",
                },
            },
            "required": ["slug", "label"],
        },
    ),
    Tool(
        name="import_template",
        description=(
            "Importe un modèle global (issu de list_templates) dans un workspace : "
            "crée ou met à jour les types fonctionnels et leurs propriétés, et dépose "
            "les vues de liste que le template déclare (list_views) dans les blocs de "
            "ses types. "
            "ÉCRITURE : opération additive et idempotente — appeler plusieurs fois "
            "le même template sur le même workspace est sans danger. "
            "Ne supprime jamais de types existants ni de vues. "
            "Vues : une vue absente du bloc est déposée ; une vue identique au template "
            "est laissée ; une vue différente du template (modifiée dans le bloc ou "
            "changée dans le template) n'est PAS écrasée sans réponse 'overwrite' ; "
            "une vue supprimée est remise sauf réponse 'skip' ; une vue "
            "faite main n'est jamais touchée. dry_run=true annonce tout cela sans rien "
            "écrire : l'appeler d'abord pour connaître les questions (plan ask_*). "
            "require_list_view_decisions=true supprime ces défauts : chaque question "
            "doit avoir sa réponse, sinon l'import est refusé (invalid, rien d'écrit) "
            "avec error_detail {issues, unanswered, list_view_plan} pour les reposer. "
            "Retourne {applied, no_op, dry_run, adds, soft_updates, list_view_plan} : "
            "no_op=true si le workspace avait déjà la version courante du template ; "
            "list_view_plan liste chaque bloc × vue avec plan (deposit, unchanged, "
            "ask_overwrite, ask_restore, skipped_manual) et action (deposited, "
            "overwritten, restored, kept, skipped, none). "
            "Erreur si workspace_slug ou template_slug est introuvable, si une vue du "
            "template est absente ou invalide (rien n'est importé), ou si une réponse "
            "ne correspond à aucune question du plan."
        ),
        inputSchema={
            "type": "object",
            "properties": {
                "workspace_slug": {
                    "type": "string",
                    "description": "Slug du workspace cible (issu de list_workspaces)",
                },
                "template_slug": {
                    "type": "string",
                    "description": "Slug du template à importer (issu de list_templates)",
                },
                "dry_run": {
                    "type": "boolean",
                    "description": "Analyse sans écriture : rend le plan qui serait appliqué",
                    "default": False,
                },
                "list_view_decisions": DECISIONS_JSON_SCHEMA,
                "require_list_view_decisions": REQUIRE_DECISIONS_JSON_SCHEMA,
            },
            "required": ["workspace_slug", "template_slug"],
        },
    ),
    Tool(
        name="create_block",
        description=(
            "Crée un bloc de données dans un workspace. "
            "ÉCRITURE : le bloc est immédiatement visible dans l'interface. "
            "functional_type_slug doit exister dans le workspace ; si template_slug "
            "est fourni, le template est importé automatiquement avant la création "
            "(idempotent — sans danger si déjà importé). "
            "Les vues de liste du template du type (list_views) sont déposées dans le "
            "nouveau bloc ; aucun autre bloc n'est modifié. "
            "slug doit être unique dans le workspace (minuscules, tirets). "
            "parent_slug est optionnel : si fourni, le bloc est enfant d'un autre bloc "
            "(contrainte miroir : le type du bloc doit être enfant du type du parent). "
            "Retourne le slug, le label et l'id du bloc créé."
        ),
        inputSchema={
            "type": "object",
            "properties": {
                "workspace_slug": {
                    "type": "string",
                    "description": "Slug du workspace cible (issu de list_workspaces)",
                },
                "slug": {
                    "type": "string",
                    "description": "Identifiant unique du bloc dans le workspace",
                },
                "label": {
                    "type": "string",
                    "description": "Nom affiché du bloc",
                },
                "functional_type_slug": {
                    "type": "string",
                    "description": "Type fonctionnel du bloc (doit exister dans le workspace)",
                },
                "parent_slug": {
                    "type": "string",
                    "description": "Slug du bloc parent (optionnel — omis = bloc racine)",
                },
                "template_slug": {
                    "type": "string",
                    "description": (
                        "Slug d'un template global à importer avant la création "
                        "(optionnel — utile si le type n'est pas encore dans le workspace)"
                    ),
                },
            },
            "required": ["workspace_slug", "slug", "label", "functional_type_slug"],
        },
    ),
    Tool(
        name="list_blocks",
        description=(
            "Liste l'ossature complète des blocs d'un workspace. "
            "LECTURE : aucun effet de bord. "
            "Retourne pour chaque bloc : slug, label, functional_type_slug (type de "
            "sa racine), parent_slug (null si bloc racine) et exposed. "
            "À utiliser avant create_document (pour connaître les blocs et leur type) "
            "et avant delete_block, pour ne pas créer de bloc ad hoc en doublon."
        ),
        inputSchema={
            "type": "object",
            "properties": {
                "workspace_slug": {
                    "type": "string",
                    "description": "Slug du workspace (issu de list_workspaces)",
                },
            },
            "required": ["workspace_slug"],
        },
    ),
    Tool(
        name="delete_block",
        description=(
            "Supprime un bloc d'un workspace. "
            "SUPPRESSION EN CASCADE : les blocs enfants et TOUS les documents du "
            "sous-arbre (avec leurs valeurs, versions et historique) sont détruits. "
            "Irréversible. "
            "GARDE : si le bloc a des dépendants (blocs enfants ou documents), l'appel "
            "est refusé (erreur avec child_blocks / documents / dependents) tant que "
            "confirm=true n'est pas fourni ; relire ces valeurs avant de confirmer. "
            "Un bloc vide se supprime sans confirm. "
            "Retourne {deleted: true, block_slug} en cas de succès."
        ),
        inputSchema={
            "type": "object",
            "properties": {
                "workspace_slug": {
                    "type": "string",
                    "description": "Slug du workspace",
                },
                "block_slug": {
                    "type": "string",
                    "description": "Slug du bloc à supprimer",
                },
                "confirm": {
                    "type": ["boolean", "string"],
                    "description": (
                        "true pour confirmer la suppression en cascade quand le bloc "
                        "a des dépendants (défaut false ; cf. dependents dans la "
                        "réponse d'erreur pour connaître le nombre concerné)"
                    ),
                },
            },
            "required": ["workspace_slug", "block_slug"],
        },
    ),
    Tool(
        name="create_api_profile",
        description=(
            "Crée un profil d'accès API avec un périmètre limité à UN workspace. "
            "ÉCRITURE : le profil est immédiatement utilisable pour générer des clés. "
            "name doit être unique parmi les profils de l'utilisateur système. "
            "workspace_slug doit exister : un slug inconnu est refusé et aucun "
            "profil n'est créé (utiliser list_workspaces pour le vérifier). "
            "Le profil et son périmètre sont posés dans la même transaction. "
            "read_only=true (défaut) : lecture seule sur tout le workspace. "
            "read_only=false : lecture et écriture sur tout le workspace. "
            "description est optionnelle. "
            "Retourne le profile_id à passer à generate_api_key."
        ),
        inputSchema={
            "type": "object",
            "properties": {
                "name": {
                    "type": "string",
                    "description": "Nom unique du profil (ex. 'lecture-projet-alpha')",
                },
                "workspace_slug": {
                    "type": "string",
                    "description": "Slug du workspace dont l'accès est accordé",
                },
                "read_only": {
                    "type": ["boolean", "string"],
                    "description": "true = lecture seule (défaut), false = lecture+écriture",
                },
                "description": {
                    "type": "string",
                    "description": "Description optionnelle du profil",
                },
            },
            "required": ["name", "workspace_slug"],
        },
    ),
    Tool(
        name="generate_api_key",
        description=(
            "Génère une clé API pour un profil existant. "
            "ÉCRITURE : la clé brute (dfk_...) n'est retournée qu'une seule fois — "
            "elle ne peut pas être récupérée ultérieurement. "
            "profile_id est l'UUID retourné par create_api_profile ou list_api_profiles. "
            "label identifie l'usage de la clé (ex. 'script-ci', 'integration-x'). "
            "Retourne {key, key_prefix, profile_name} — stocker key immédiatement."
        ),
        inputSchema={
            "type": "object",
            "properties": {
                "profile_id": {
                    "type": "string",
                    "format": "uuid",
                    "description": "UUID du profil (issu de create_api_profile)",
                },
                "label": {
                    "type": "string",
                    "description": "Label identifiant l'usage de la clé",
                },
            },
            "required": ["profile_id", "label"],
        },
    ),
    Tool(
        name="list_block_properties",
        description=(
            "Introspecte le schéma de propriétés d'un bloc SANS fournir de doc_id. "
            "Découverte dynamique : les slugs de propriétés (dont le statut) sont propres "
            "à chaque type fonctionnel. Retourne, pour le type racine du bloc ET ses types "
            "descendants (les seuls instanciables dans le bloc), la liste des propriétés : "
            "prop_slug, label, type (text|int|date|bool|url|float|restricted_list|reference), "
            "required, default_value ; pour restricted_list, allowed_values (slug+label). "
            "À utiliser avant set_property_value pour connaître les valeurs autorisées sans "
            "lire un document témoin. Lecture seule."
        ),
        inputSchema={
            "type": "object",
            "properties": {
                "workspace_slug": {"type": "string", "description": "Slug du workspace"},
                "block_slug": {"type": "string", "description": "Slug du bloc à introspecter"},
            },
            "required": ["workspace_slug", "block_slug"],
        },
    ),
    Tool(
        name="list_block_objects",
        description=(
            "Liste les documents (objets) d'un bloc AVEC leurs valeurs de propriétés, "
            "en une requête et de façon PAGINÉE (page 1-based, page_size borné). Chaque "
            "objet porte id, title, functional_type_slug et la liste de ses valeurs "
            "(prop_slug, type, value pour les scalaires, allowed_value_slug/label pour les "
            "restricted_list). Évite de lire chaque document un par un. Combiner avec "
            "list_block_properties pour interpréter les valeurs. Lecture seule."
        ),
        inputSchema={
            "type": "object",
            "properties": {
                "workspace_slug": {"type": "string", "description": "Slug du workspace"},
                "block_slug": {"type": "string", "description": "Slug du bloc"},
                "page": {"type": "integer", "description": "Numéro de page (1-based, défaut 1)"},
                "page_size": {
                    "type": "integer",
                    "description": "Taille de page (défaut 50, max 200)",
                },
            },
            "required": ["workspace_slug", "block_slug"],
        },
    ),
    Tool(
        name="list_block_views",
        description=(
            "Liste les VUES DE LISTE d'un bloc (documents de grammaire `list-view`, rangés "
            "à part des objets). Chaque entrée : id, title, slug, updated_at. Les vues "
            "n'apparaissent jamais dans list_block_objects / query_documents / "
            "list_block_tree. Lecture seule."
        ),
        inputSchema={
            "type": "object",
            "properties": {
                "workspace_slug": {"type": "string", "description": "Slug du workspace"},
                "block_slug": {"type": "string", "description": "Slug du bloc"},
            },
            "required": ["workspace_slug", "block_slug"],
        },
    ),
    Tool(
        name="create_list_view",
        description=(
            "Crée une VUE DE LISTE dans un bloc : un document de grammaire `list-view` "
            "(name ; levels[] avec `in` = types ; columns {type: [props]} ; filters "
            "[{property, type, display:tags}]). Validée contre les types/propriétés du "
            "workspace (422 si un type/propriété cité est inconnu, ou si un filtre tags "
            "porte sur une propriété sans valeurs). La vue est rangée à part des objets ; "
            "la lire/modifier/supprimer ensuite via get_document / update_document / "
            "delete_document avec l'id retourné. Écriture."
        ),
        inputSchema={
            "type": "object",
            "properties": {
                "workspace_slug": {"type": "string", "description": "Slug du workspace"},
                "block_slug": {"type": "string", "description": "Slug du bloc"},
                "title": {"type": "string", "description": "Titre de la vue"},
                "slug": {
                    "type": "string",
                    "description": (
                        "Slug optionnel : minuscules, chiffres et tirets, 2–80 car.,"
                        " alphanumérique aux deux bouts ; unique parmi les documents"
                        " racines du workspace (une vue en est un)"
                    ),
                },
                "content": {
                    "type": "string",
                    "description": "Corps YAML de la vue (grammaire list-view)",
                },
            },
            "required": ["workspace_slug", "block_slug", "title", "content"],
        },
    ),
    Tool(
        name="query_documents",
        description=(
            "Moteur de requête PAGINÉ sur les documents d'un bloc (QuerySpec) : filtres typés, "
            "tri multi-clé, projection, sélection par type. Retourne la forme paginée de "
            "list_block_objects (total, has_next, objects avec valeurs). Lecture seule.\n"
            "- filters (rétro-compatible) : objet {prop_slug: valeur} → égalité.\n"
            "- where : liste de clauses [{prop, op, value|values}]. Opérateurs par type : "
            "text/url = eq|contains|starts_with ; int/float = eq|lt|gt|between ([min,max]) ; "
            "date = eq|before|after|between ; restricted_list = eq|in (values=[slugs]) ; "
            "bool/reference = eq. Un opérateur incompatible avec le type renvoie une erreur "
            "listant les opérateurs valides.\n"
            "- sort : liste [{key, dir}] (key = prop_slug | title | created_at ; dir = asc|desc ; "
            "restricted_list trié par ordre de pipeline).\n"
            "- projection : liste de prop_slug à remonter (défaut : toutes).\n"
            "- type_slugs : restreint aux types FONCTIONNELS donnés (ce que le document "
            "représente métier : epic, article…).\n"
            "- content_types : restreint aux types de CONTENU donnés (la grammaire du corps : "
            "'md', 'table-schema', 'model-layout'…). À NE PAS confondre avec type_slugs — les "
            "deux axes sont indépendants et se combinent.\n"
            "- parent_id : UUID d'un document → ses enfants DIRECTS seulement, combiné en ET "
            "avec les autres filtres. C'est la façon de lister les enfants d'un epic ou d'une "
            "section sans paginer le bloc entier. Un parent inexistant rend une page vide. "
            "Pour toute la sous-arborescence d'un coup, utiliser list_block_tree.\n"
            "- page / page_size (défaut 50, max 100)."
        ),
        inputSchema={
            "type": "object",
            "properties": {
                "workspace_slug": {"type": "string", "description": "Slug du workspace"},
                "block_slug": {"type": "string", "description": "Slug du bloc"},
                "filters": {
                    "type": "object",
                    "description": "Filtre d'égalité {prop_slug: valeur} (rétro-compatible)",
                    "additionalProperties": {"type": "string"},
                },
                "where": {
                    "type": "array",
                    "description": "Clauses typées [{prop, op, value|values}]",
                    "items": {"type": "object"},
                },
                "sort": {
                    "type": "array",
                    "description": "Tri multi-clé [{key, dir}]",
                    "items": {"type": "object"},
                },
                "projection": {
                    "type": "array",
                    "description": "prop_slug à remonter (défaut : toutes)",
                    "items": {"type": "string"},
                },
                "type_slugs": {
                    "type": "array",
                    "description": "Restreindre aux types FONCTIONNELS donnés (epic, article…)",
                    "items": {"type": "string"},
                },
                "content_types": {
                    "type": "array",
                    "description": (
                        "Restreindre aux types de CONTENU donnés ('md', 'table-schema', "
                        "'model-layout'…) — la grammaire du corps, PAS le type fonctionnel"
                    ),
                    "items": {"type": "string"},
                },
                "parent_id": {
                    "type": "string",
                    "description": (
                        "UUID d'un document : restreint à ses enfants DIRECTS. Se combine "
                        "en ET avec les autres filtres. Pour toute la sous-arborescence, "
                        "utiliser list_block_tree"
                    ),
                },
                "page": {"type": "integer", "description": "Numéro de page (1-based, défaut 1)"},
                "page_size": {
                    "type": "integer",
                    "description": "Taille de page (défaut 50, max 100)",
                },
            },
            "required": ["workspace_slug", "block_slug"],
        },
    ),
    Tool(
        name="list_block_tree",
        description=(
            "Arbre des documents d'un bloc (mode browse), PAGINÉ sur les RACINES "
            "(≤100/page). À utiliser quand tu veux TOUTE la hiérarchie d'un bloc en un "
            "appel (plusieurs niveaux d'un coup). Pour les enfants d'UN document précis, "
            "préférer query_documents(parent_id=…) : c'est plus ciblé, et ça sait filtrer, "
            "trier et projeter — ce que cet outil ne sait pas faire. "
            "Chaque racine porte son sous-arbre complet (children récursif) "
            "et les valeurs de propriétés de chaque nœud. total/has_next comptent les "
            "racines seules : les enfants d'une racine incluse ne consomment pas le "
            "page_size. Chaque nœud : id, title, functional_type_slug, parent_id, "
            "properties, children. Lecture seule."
        ),
        inputSchema={
            "type": "object",
            "properties": {
                "workspace_slug": {"type": "string", "description": "Slug du workspace"},
                "block_slug": {"type": "string", "description": "Slug du bloc"},
                "sort_key": {
                    "type": "string",
                    "enum": ["title", "updated_at"],
                    "description": (
                        "Clé de tri, appliquée aux racines ET aux enfants de chaque "
                        "parent (défaut : title). Trié par le serveur, donc correct à "
                        "travers la pagination"
                    ),
                },
                "sort_dir": {
                    "type": "string",
                    "enum": ["asc", "desc"],
                    "description": "Sens du tri (défaut : asc)",
                },
                "page": {"type": "integer", "description": "Numéro de page (1-based, défaut 1)"},
                "page_size": {
                    "type": "integer",
                    "description": "Racines par page (défaut 50, max 100)",
                },
            },
            "required": ["workspace_slug", "block_slug"],
        },
    ),
    Tool(
        name="sync_child_documents",
        description=(
            "Synchronise en une opération d'ensemble les documents enfants d'un "
            "parent à partir d'une propriété de corrélation 'external_id'. "
            "ÉCRITURE : réconcilie une livraison (items) avec les enfants existants "
            "du parent, du type child_type_slug. "
            "Par item (external_id obligatoire) : présent en base ET dans items → "
            "update (titre/contenu/propriétés qui diffèrent) ou unchanged si rien ne "
            "change ; absent en base → create (enfant du parent). "
            "Si exhaustive=true, un enfant présent en base mais absent des items voit "
            "sa propriété 'status' passée à 'removed_at_source' (JAMAIS de "
            "suppression) → removed_marked ; s'il l'est déjà, unchanged. "
            "exhaustive=false → aucun marquage de retrait. "
            "Opération idempotente : un rejeu à l'identique n'écrit rien. "
            "Le type enfant DOIT posséder une propriété 'external_id' ; le marquage de "
            "retrait exige une propriété 'status' (restricted_list) avec une valeur "
            "autorisée 'removed_at_source' — sinon l'item concerné est reporté dans "
            "'errors' sans faire échouer l'opération. "
            "Si plusieurs enfants existants portent le même external_id, la clé est "
            "ambiguë : elle est ignorée (ni update, ni create, ni marquage de retrait) "
            "et la collision est reportée dans 'errors' avec les ids concernés. "
            "Retourne {created, updated, unchanged, removed_marked} (listes d'ids), "
            "counts (compteurs) et errors (items en échec)."
        ),
        inputSchema={
            "type": "object",
            "properties": {
                "workspace_slug": {"type": "string", "description": "Slug du workspace"},
                "parent_id": {
                    "type": "string",
                    "format": "uuid",
                    "description": "UUID du document parent dont on synchronise les enfants",
                },
                "child_type_slug": {
                    "type": "string",
                    "description": "Slug du type fonctionnel des enfants (ex. 'capture_item')",
                },
                "items": {
                    "type": "array",
                    "description": (
                        "Liste des items à synchroniser. Chaque item : external_id "
                        "(chaîne, obligatoire — clé de corrélation), title (chaîne), "
                        "contenu (chaîne markdown, optionnel), properties (objet "
                        "{slug: valeur} optionnel ; pour une restricted_list, la valeur "
                        "est le slug de la valeur autorisée). Un 'external_id' placé "
                        "dans properties n'est jamais écrit — la clé de corrélation "
                        "reste celle de l'item — et la divergence est reportée dans "
                        "'errors'."
                    ),
                    "items": {"type": "object"},
                },
                "exhaustive": {
                    "type": ["boolean", "string"],
                    "description": (
                        "true = les enfants absents des items sont marqués retirés "
                        "(status=removed_at_source) ; false (défaut) = aucun marquage"
                    ),
                    "default": False,
                },
            },
            "required": ["workspace_slug", "parent_id", "child_type_slug", "items"],
        },
    ),
    Tool(
        name="find_by_dedup_key",
        description=(
            "Recherche les documents d'un workspace par CLEF DE DÉDOUBLONNAGE. "
            "Le `text` fourni est normalisé (trim + minuscules) puis hashé en "
            "sha256 côté serveur ; retourne tous les documents dont la clef "
            "correspond (0..N — aucune unicité n'est imposée). Typiquement appelé "
            "AVANT un dépôt idempotent : un résultat vide (total=0) signifie « pas "
            "encore stocké ». Retourne {dedup_sha256, total, documents[]}. "
            "Lecture seule — aucun effet de bord."
        ),
        inputSchema={
            "type": "object",
            "properties": {
                "workspace_slug": {"type": "string", "description": "Slug du workspace"},
                "text": {
                    "type": "string",
                    "description": (
                        "Clef de dédoublonnage en clair (normalisée trim+minuscules "
                        "puis hashée en sha256 côté serveur)"
                    ),
                },
            },
            "required": ["workspace_slug", "text"],
        },
    ),
    Tool(
        name="set_dedup_key",
        description=(
            "Pose la CLEF DE DÉDOUBLONNAGE d'un document. Le `text` est normalisé "
            "(trim + minuscules) puis stocké sous forme de sha256 — la clef en "
            "clair n'est jamais conservée. ÉCRITURE. La clef est nullable et NON "
            "unique : poser la même valeur sur deux documents est autorisé (c'est "
            "l'appelant qui décide d'un doublon, l'application ne l'empêche pas). "
            "Un `text` vide ou omis efface la clef (remet à null). Retourne "
            "{updated, doc_id, dedup_sha256}."
        ),
        inputSchema={
            "type": "object",
            "properties": {
                "workspace_slug": {"type": "string", "description": "Slug du workspace"},
                "doc_id": {"type": "string", "format": "uuid", "description": "UUID du document"},
                "text": {
                    "type": "string",
                    "description": "Clef de dédoublonnage en clair ; vide ou omis = efface la clef",
                },
            },
            "required": ["workspace_slug", "doc_id"],
        },
    ),
    Tool(
        name="list_workspace_members",
        description=(
            "Liste les membres d'un workspace : email et role ('owner' | 'member'). "
            "Retourne aussi owner_email (propriétaire du workspace, distinct des "
            "membres explicites ; null si aucun owner). "
            "Lecture seule — aucun effet de bord."
        ),
        inputSchema={
            "type": "object",
            "properties": {
                "workspace_slug": {"type": "string", "description": "Slug du workspace"},
            },
            "required": ["workspace_slug"],
        },
    ),
    Tool(
        name="add_workspace_member",
        description=(
            "Ajoute un utilisateur comme membre d'un workspace (accès à tout son "
            "contenu). ÉCRITURE. "
            "L'utilisateur est résolu par son email et doit être validé et non "
            "désactivé, sinon erreur. role vaut 'member' (défaut) ou 'owner'. "
            "Ré-appeler avec un role différent met à jour le rôle (idempotent). "
            "GARDE : seuls l'owner du workspace ou un superadmin peuvent gérer les "
            "membres."
        ),
        inputSchema={
            "type": "object",
            "properties": {
                "workspace_slug": {"type": "string", "description": "Slug du workspace"},
                "member_email": {
                    "type": "string",
                    "description": "Email de l'utilisateur à ajouter (doit exister, validé, actif)",
                },
                "role": {
                    "type": "string",
                    "enum": ["owner", "member"],
                    "description": "Rôle du membre (défaut 'member')",
                },
            },
            "required": ["workspace_slug", "member_email"],
        },
    ),
    Tool(
        name="remove_workspace_member",
        description=(
            "Retire un membre d'un workspace (l'utilisateur perd l'accès s'il n'est "
            "ni owner ni superadmin). ÉCRITURE. "
            "L'utilisateur est résolu par son email. "
            "GARDE : seuls l'owner du workspace ou un superadmin peuvent gérer les "
            "membres."
        ),
        inputSchema={
            "type": "object",
            "properties": {
                "workspace_slug": {"type": "string", "description": "Slug du workspace"},
                "member_email": {
                    "type": "string",
                    "description": "Email du membre à retirer",
                },
            },
            "required": ["workspace_slug", "member_email"],
        },
    ),
    Tool(
        name="find_referencing_documents",
        description=(
            "Retourne toutes les pages qui RÉFÉRENCENT une page cible (backlinks), "
            "en fusionnant DEUX sources : un lien de contenu markdown "
            "(docflow://doc/...) OU une propriété de type reference pointant la "
            "cible. À utiliser AVANT un copier→supprimer pour vérifier qu'aucune "
            "page ne pointe encore vers la cible (liens qui deviendraient cassés). "
            "Chaque entrée : source_id (UUID de la page source), source_title, "
            "block_slug (slug du bloc de la source), via ('content' ou 'property') ; "
            "pour via='property', prop_slug (slug de la propriété reference) ; "
            "pour via='content', label (libellé du lien). "
            "Retourne {error: ...} si le document ou le workspace est introuvable. "
            "Lecture seule — aucun effet de bord."
        ),
        inputSchema={
            "type": "object",
            "properties": {
                "workspace_slug": {"type": "string", "description": "Slug du workspace"},
                "doc_id": {
                    "type": "string",
                    "format": "uuid",
                    "description": "UUID de la page cible dont on veut les backlinks",
                },
            },
            "required": ["workspace_slug", "doc_id"],
        },
    ),
    Tool(
        name="search_documents",
        description=(
            "Recherche PLEIN-TEXTE (titre + contenu) sur TOUS les workspaces "
            "accessibles à l'appelant — pas de workspace_slug, le périmètre suit "
            "les droits de l'identité courante. Complète query_documents (qui, "
            "lui, filtre par propriétés dans UN bloc) : ici c'est une recherche "
            "libre par mot-clé sur le titre et le corps markdown. "
            "Chaque résultat : {id, title, slug, version (révision courante), url "
            "(ressource API du document), app_url (lien d'ouverture IHM), type, "
            "workspace_slug, workspace_label, block_slug} — les correspondances "
            "de titre remontent en premier. "
            "Paramètres : q (1..200 car.), limit (1..50, défaut 10). "
            "Lecture seule — aucun effet de bord."
        ),
        inputSchema={
            "type": "object",
            "properties": {
                "q": {
                    "type": "string",
                    "minLength": 1,
                    "maxLength": 200,
                    "description": "Terme recherché (titre + contenu)",
                },
                "limit": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 50,
                    "description": "Nombre de résultats (1..50, défaut 10)",
                },
            },
            "required": ["q"],
        },
    ),
    *artifact_tools.ARTIFACT_TOOLS,
    *dataset_tools.DATASET_TOOLS,
    *template_update_tools.TEMPLATE_UPDATE_TOOLS,
]

# Le contrat d'erreur est annoncé UNE fois au niveau du serveur plutôt que
# répété dans 40 descriptions d'outils : un client le lit à la connexion, et il
# ne peut pas diverger d'un outil à l'autre.
mcp_server = Server(
    "docflow",
    instructions=(
        "Erreurs : tout échec rend {error: <phrase lisible>, error_code: <code>} "
        "et est marqué isError. Brancher sur error_code, jamais sur le texte. "
        "Codes : " + ", ".join(sorted(errors.ALL_CODES)) + ". "
        "Quand il y a plus à dire, error_detail porte le contexte utile "
        "(état courant d'un conflit de version, anomalies de validation, "
        "dépendants d'une suppression refusée)."
    ),
)


def configure(pool: asyncpg.Pool, settings: Settings | None = None) -> None:
    global _pool, _settings
    _pool = pool
    _settings = settings


def _get_pool() -> asyncpg.Pool:
    if _pool is None:
        raise RuntimeError("MCP server not configured — call configure(pool)")
    return _pool


def _author_label() -> str | None:
    """Libellé d'auteur pour les écritures : l'acteur OBO s'il est résolu,
    sinon l'identité de la session (JWT ou propriétaire de la clé API)."""
    session = current_session()
    if session is None:
        return None
    if session.actor_user is not None:
        return session.actor_user.label
    return session.user.label


def _text(data: object) -> list[TextContent]:
    return [TextContent(type="text", text=json.dumps(data, default=str))]


_TOOLS_BY_NAME = {tool.name: tool for tool in _TOOLS}


@mcp_server.list_tools()  # type: ignore[no-untyped-call,untyped-decorator]
async def _list_tools() -> list[Tool]:
    return _TOOLS


# Autorisations par outil pour les sessions ouvertes par clé API : outil → écriture ?
# Le périmètre visé vient de arguments["workspace_slug"] (+ block_slug si l'outil le porte).
_WS_TOOLS: dict[str, bool] = {
    "list_types": False,
    "list_documents": False,
    "get_document": False,
    "list_property_values": False,
    "get_property_value": False,
    "create_document": True,
    "update_document": True,
    "set_document_parent": True,
    "delete_document": True,
    "sync_child_documents": True,
    "workspace_exists": False,
    "block_exists": False,
    "get_block_type": False,
    "set_property_value": True,
    "create_block": True,
    "list_blocks": False,
    "delete_block": True,
    "list_block_properties": False,
    "list_block_objects": False,
    "query_documents": False,
    "list_block_tree": False,
    "list_block_views": False,
    "create_list_view": True,
    "find_by_dedup_key": False,
    "set_dedup_key": True,
    "list_workspace_members": False,
    "add_workspace_member": True,
    "remove_workspace_member": True,
    "find_referencing_documents": False,
    **artifact_tools.ARTIFACT_WS_TOOLS,
    **dataset_tools.DATASET_WS_TOOLS,
}

# Outils structurels : réservés aux profils admin quand la session vient d'une clé API.
# create_api_profile / generate_api_key permettraient sinon à une clé scopée de
# fabriquer un profil admin et d'escalader hors de son périmètre.
# Mise à jour groupée des templates : comme import_template, et son périmètre
# « propriétaire » ignore les scopes de la clé.
_ADMIN_TOOLS = frozenset(
    {
        "create_workspace",
        "import_template",
        "create_api_profile",
        "generate_api_key",
        "preview_template_updates",
        "apply_template_updates",
    }
)


def _check_tool_authz(name: str, arguments: dict[str, object]) -> list[TextContent] | None:
    """Applique le profil de la clé API à l'outil demandé ; None = autorisé.

    Session JWT (ou profil admin) → aucune restriction, comme sur l'API REST.
    Miroir de check_api_key_scope / require_api_key_admin_write (auth/deps.py).
    """
    session = current_session()
    if session is None or session.unrestricted:
        return None
    # create_block AVEC template_slug réalise un import structurel : il exige donc
    # le même niveau qu'import_template (admin write), pas un simple write de scope.
    admin_required = name in _ADMIN_TOOLS or (
        name == "create_block" and bool(arguments.get("template_slug"))
    )
    if admin_required:
        return _text(
            errors.err(errors.FORBIDDEN, f"outil {name} : clé API non-admin, opération interdite")
        )
    if name in _WS_TOOLS:
        ws_slug = str(arguments.get("workspace_slug", ""))
        raw_block = arguments.get("block_slug")
        block_slug = str(raw_block) if raw_block else None
        assert session.api_key_scopes is not None  # unrestricted a déjà filtré None
        if not scope_allows(session.api_key_scopes, ws_slug, block_slug, _WS_TOOLS[name]):
            return _text(
                errors.err(errors.FORBIDDEN, f"outil {name} : hors du périmètre de la clé API")
            )
    return None


async def _check_user_access(
    pool: asyncpg.Pool, name: str, arguments: dict[str, object]
) -> list[TextContent] | None:
    """Applique l'accès-utilisateur (owner/membre/superadmin) au workspace visé.

    Se cumule avec ``_check_tool_authz`` (scope de clé) : une session clé API
    doit satisfaire les deux. Superadmin (``is_admin``) → bypass. ``create_workspace``
    est exempté (il crée un nouveau workspace). Si le workspace n'existe pas, on
    laisse le handler répondre son 404 habituel.
    """
    session = current_session()
    if session is None:
        return None
    # Décision « attribution seule » : les droits se jugent TOUJOURS sur le
    # porteur de la clé, jamais sur l'acteur OBO (forgeable par le porteur —
    # le secret HMAC de verify_actor est la clé API elle-même).
    user = require_identity()
    if user.is_admin or name == "create_workspace":
        return None
    if name in _WS_TOOLS or name == "import_template":
        ws_slug = str(arguments.get("workspace_slug", ""))
        async with pool.acquire() as conn:
            ws_key: uuid.UUID | None = await conn.fetchval(
                "SELECT workspace_technical_key FROM workspace WHERE slug = $1", ws_slug
            )
            if ws_key is None:
                return None
            if not await user_can_access_workspace(conn, ws_key, user):
                return _text(
                    errors.err(
                        errors.FORBIDDEN,
                        f"outil {name} : accès refusé au workspace '{ws_slug}' pour l'utilisateur",
                    )
                )
    return None


def _payload_of(result: Sequence[TextContent | ImageContent]) -> object:
    """Contenu JSON d'une réponse d'outil, ou None si ce n'en est pas une.

    Une réponse d'outil docflow est un unique bloc texte portant du JSON ; tout
    le reste (image, multi-blocs, texte libre) est par construction un succès.
    """
    if len(result) == 1 and isinstance(result[0], TextContent):
        try:
            return json.loads(result[0].text)
        except (ValueError, TypeError):
            return None
    return None


def _finalize_tool_result(
    result: Sequence[TextContent | ImageContent],
    payload: object = _UNSET,
) -> Sequence[TextContent | ImageContent] | CallToolResult:
    """Marque `isError` sur une réponse d'échec métier.

    Les handlers signalent une erreur en renvoyant un contenu `{"error": ...}`
    (validation, introuvable, autorisation…). Sans marquage, le SDK MCP conclut
    au succès et la gateway répond `ok:true / 200` pour un échec — trompeur. On
    convertit donc ces réponses en `CallToolResult(isError=True)` : le contenu
    (message d'erreur) est préservé, mais le statut reflète l'échec.

    `payload` évite de re-décoder le JSON que l'appelant a déjà lu pour le
    journal ; omis, il est décodé ici.
    """
    if payload is _UNSET:
        payload = _payload_of(result)
    if errors.is_error(payload):
        return CallToolResult(content=list(result), isError=True)
    return result


@mcp_server.call_tool()  # type: ignore[untyped-decorator]
async def _call_tool(
    name: str, arguments: dict[str, object]
) -> Sequence[TextContent | ImageContent] | CallToolResult:
    # Point de passage UNIQUE de tous les appels : c'est ici, et nulle part
    # ailleurs, qu'on sait à la fois ce qui a été demandé et ce qui en est
    # ressorti. Journaliser plus haut manquerait l'issue, plus bas manquerait
    # les appels qui n'atteignent pas leur handler (outil inconnu, refus).
    with calllog.ToolCall(name, arguments) as call:
        result = await _dispatch_tool(name, arguments)
        payload = _payload_of(result)
        call.record(payload)
        return _finalize_tool_result(result, payload)


async def _dispatch_tool(
    name: str, arguments: dict[str, object]
) -> Sequence[TextContent | ImageContent]:
    pool = _get_pool()

    # Avant tout le reste : un appel mal formé ne touche ni la base ni un handler.
    # Un outil absent du catalogue suit son cours jusqu'à `unknown_tool`.
    tool = _TOOLS_BY_NAME.get(name)
    refused = unknown_argument_error(tool, arguments) if tool is not None else None
    if refused is not None:
        return _text(refused)

    denied = _check_tool_authz(name, arguments)
    if denied is not None:
        return denied

    denied = await _check_user_access(pool, name, arguments)
    if denied is not None:
        return denied

    if name == "list_workspaces":
        return await _list_workspaces(pool)
    if name == "list_types":
        return await _list_types(pool, str(arguments.get("workspace_slug", "")))
    if name == "list_documents":
        return await _list_documents(pool, str(arguments.get("workspace_slug", "")))
    if name == "get_document":
        return await _get_document(
            pool,
            str(arguments.get("workspace_slug", "")),
            str(arguments.get("doc_id", "")),
            arguments.get("version"),
        )
    if name == "create_document":
        return await _create_document(pool, arguments)
    if name == "update_document":
        return await _update_document(pool, arguments)
    if name == "set_document_parent":
        return await _set_document_parent(pool, arguments)
    if name == "delete_document":
        return await _delete_document(pool, arguments)
    if name == "sync_child_documents":
        return await _sync_child_documents(pool, arguments)
    if name == "find_by_dedup_key":
        return await _find_by_dedup_key(pool, arguments)
    if name == "set_dedup_key":
        return await _set_dedup_key(pool, arguments)
    if name == "workspace_exists":
        return await _workspace_exists(pool, str(arguments.get("workspace_slug", "")))
    if name == "block_exists":
        return await _block_exists(
            pool,
            str(arguments.get("workspace_slug", "")),
            str(arguments.get("block_slug", "")),
        )
    if name == "get_block_type":
        return await _get_block_type(
            pool,
            str(arguments.get("workspace_slug", "")),
            str(arguments.get("block_slug", "")),
        )
    if name == "list_property_values":
        return await _list_property_values(
            pool,
            str(arguments.get("workspace_slug", "")),
            str(arguments.get("doc_id", "")),
        )
    if name == "get_property_value":
        return await _get_property_value(
            pool,
            str(arguments.get("workspace_slug", "")),
            str(arguments.get("doc_id", "")),
            str(arguments.get("prop_slug", "")),
        )
    if name == "set_property_value":
        return await _set_property_value(pool, arguments)
    if name == "list_templates":
        return await _list_templates()
    if name == "export_template":
        return await _export_template(str(arguments.get("template_slug", "")))
    if name == "get_template_yaml":
        return await _get_template_yaml(str(arguments.get("template_slug", "")))
    if name == "create_workspace":
        return await _create_workspace(pool, arguments)
    if name == "import_template":
        return await _import_template(pool, arguments)
    if name == "create_block":
        return await _create_block(pool, arguments)
    if name == "list_blocks":
        return await _list_blocks(pool, str(arguments.get("workspace_slug", "")))
    if name == "delete_block":
        return await _delete_block(pool, arguments)
    if name == "list_block_properties":
        return await _list_block_properties(
            pool,
            str(arguments.get("workspace_slug", "")),
            str(arguments.get("block_slug", "")),
        )
    if name == "list_block_objects":
        return await _list_block_objects(pool, arguments)
    if name == "query_documents":
        return await _query_documents(pool, arguments)
    if name == "list_block_tree":
        return await _list_block_tree(pool, arguments)
    if name == "list_block_views":
        return await _list_block_views(pool, arguments)
    if name == "create_list_view":
        return await _create_list_view(pool, arguments)
    if name == "create_api_profile":
        return await _create_api_profile(pool, arguments)
    if name == "generate_api_key":
        return await _generate_api_key(pool, arguments)
    if name == "find_referencing_documents":
        return await _find_referencing_documents(pool, arguments)
    if name == "search_documents":
        return await _search_documents(pool, arguments)
    if name == "list_workspace_members":
        return await _list_workspace_members(pool, arguments)
    if name == "add_workspace_member":
        return await _add_workspace_member(pool, arguments)
    if name == "remove_workspace_member":
        return await _remove_workspace_member(pool, arguments)
    if name == "preview_template_updates":
        return await template_update_tools.handle_preview_template_updates(pool, arguments)
    if name == "apply_template_updates":
        return await template_update_tools.handle_apply_template_updates(pool, arguments)
    if name == "create_upload":
        return await artifact_tools.handle_create_upload(pool, _settings, arguments)
    if name == "create_artifact":
        return await artifact_tools.handle_create_artifact(pool, _settings, arguments)
    if name == "update_artifact":
        return await artifact_tools.handle_update_artifact(pool, _settings, arguments)
    if name == "patch_artifact":
        return await artifact_tools.handle_patch_artifact(pool, _settings, arguments)
    if name == "prune_artifact_revisions":
        return await artifact_tools.handle_prune_artifact_revisions(pool, _settings, arguments)
    if name == "get_artifact":
        return await artifact_tools.handle_get_artifact(pool, arguments)
    if name == "get_artifact_data":
        return await artifact_tools.handle_get_artifact_data(pool, _settings, arguments)
    if name == "list_artifacts":
        return await artifact_tools.handle_list_artifacts(pool, arguments)
    if name == "get_artifact_link":
        return await artifact_tools.handle_get_artifact_link(pool, _settings, arguments)
    if name == "get_preview_link":
        return await artifact_tools.handle_get_preview_link(pool, _settings, arguments)
    if name == "get_maquette_png":
        return await artifact_tools.handle_get_maquette_png(pool, _settings, arguments)
    if name == "set_mockup_base":
        return await artifact_tools.handle_set_mockup_base(pool, _settings, arguments)
    if name == "apply_mockup_base":
        return await artifact_tools.handle_apply_mockup_base(pool, _settings, arguments)
    if name == "propagate_mockup_base":
        return await artifact_tools.handle_propagate_mockup_base(pool, _settings, arguments)
    if name == "mockup_base_drift":
        return await artifact_tools.handle_mockup_base_drift(pool, arguments)
    if name in dataset_tools.DATASET_WS_TOOLS:
        return await dataset_tools.handle(name, pool, arguments)
    return _text(errors.err(errors.UNKNOWN_TOOL, f"outil inconnu : {name}"))


async def _list_workspaces(pool: asyncpg.Pool) -> list[TextContent]:
    rows = await pool.fetch("SELECT slug, label, description FROM workspace ORDER BY slug")
    session = current_session()
    if session is not None:
        # Filtre scope de clé API (session restreinte) — inchangé.
        if not session.unrestricted:
            assert session.api_key_scopes is not None
            key_allowed = allowed_workspace_slugs(session.api_key_scopes)
            rows = [r for r in rows if r["slug"] in key_allowed]
        # Filtre accès-utilisateur (owner/membre/superadmin) : droits du porteur
        # de la clé, jamais de l'acteur OBO. None = superadmin (tout).
        # Intersection avec le scope de clé le cas échéant.
        user_allowed = await accessible_workspace_slugs(pool, session.user)
        if user_allowed is not None:
            rows = [r for r in rows if r["slug"] in user_allowed]
    return _text([dict(r) for r in rows])


async def _require_workspace(conn: asyncpg.Connection, ws_slug: str) -> uuid.UUID:
    wk: uuid.UUID | None = await conn.fetchval(
        "SELECT workspace_technical_key FROM workspace WHERE slug = $1", ws_slug
    )
    if wk is None:
        raise ValueError(f"workspace '{ws_slug}' introuvable")
    return wk


async def _required_unset_slugs(
    conn: asyncpg.Connection, wk: uuid.UUID, doc_id: uuid.UUID
) -> list[str]:
    """Slugs des propriétés *required* du type du document dont la valeur est nulle.

    Garde-fou consultatif au read : le contrat dur (422 à l'écriture, cf.
    ``assert_required_satisfied``) ne protège que les créations. Un document
    antérieur à l'ajout de la contrainte — ou dont la valeur par défaut n'a jamais
    été instanciée — peut présenter une propriété obligatoire à null. On ignore
    les propriétés à ``behavior`` (renseignées par le serveur). Le ``default_value``
    n'est PAS considéré satisfaisant ici : s'il n'a pas été matérialisé en valeur,
    le read renvoie bel et bien null et l'agent doit la renseigner.
    """
    rows = await conn.fetch(
        """
        SELECT pd.slug
        FROM properties_defs pd
        JOIN document d ON d.functional_type_ref = pd.functional_type_ref
                       AND d.workspace_technical_key = $1
                       AND d.doc_technical_key = $2
        LEFT JOIN properties_values pv ON pv.property_def_ref = pd.id
                                      AND pv.document_ref = d.doc_technical_key
        LEFT JOIN properties_value_version pvv
               ON pvv.property_value_ref = pv.id
              AND pvv.version_number = pv.version
        WHERE pd.required
          AND pd.behavior IS NULL
          AND pvv.value IS NULL
          AND pvv.allowed_value_ref IS NULL
        ORDER BY pd.slug
        """,
        wk,
        doc_id,
    )
    return [r["slug"] for r in rows]


async def _list_types(pool: asyncpg.Pool, ws_slug: str) -> list[TextContent]:
    async with pool.acquire() as conn:
        wk = await _require_workspace(conn, ws_slug)
        rows = await conn.fetch(
            "SELECT slug, label FROM functional_type "
            "WHERE workspace_technical_key = $1 ORDER BY slug",
            wk,
        )
    return _text([dict(r) for r in rows])


async def _list_documents(pool: asyncpg.Pool, ws_slug: str) -> list[TextContent]:
    async with pool.acquire() as conn:
        wk = await _require_workspace(conn, ws_slug)
        rows = await conn.fetch(
            """
            SELECT d.doc_technical_key::text AS id, d.title,
                   ft.slug AS functional_type_slug
            FROM document d
            LEFT JOIN functional_type ft ON ft.id = d.functional_type_ref
            WHERE d.workspace_technical_key = $1
            ORDER BY d.title
            """,
            wk,
        )
    return _text([dict(r) for r in rows])


async def _get_document(
    pool: asyncpg.Pool, ws_slug: str, doc_id: str, version: object = None
) -> list[TextContent]:
    try:
        doc_uuid = uuid.UUID(doc_id)
    except ValueError:
        return _text(errors.err(errors.INVALID, "doc_id : UUID invalide"))
    # Version demandée (optionnelle) : entier strict, sinon erreur explicite.
    want_version: int | None = None
    if version is not None:
        try:
            want_version = int(str(version))
        except (TypeError, ValueError):
            return _text(
                errors.err(errors.INVALID, "version : entier attendu (numéro de révision)")
            )

    async with pool.acquire() as conn:
        try:
            wk = await _require_workspace(conn, ws_slug)
        except ValueError as e:
            return _text(errors.err(errors.NOT_FOUND, e))
        head = await conn.fetchrow(
            """
            SELECT d.doc_technical_key::text AS id, d.title, d.version AS current_version,
                   dv.content AS contenu,
                   d.type AS content_type,
                   ft.slug AS functional_type_slug
            FROM document d
            LEFT JOIN functional_type ft ON ft.id = d.functional_type_ref
            LEFT JOIN document_version dv
                   ON dv.document_ref = d.doc_technical_key
                  AND dv.version_number = d.version
            WHERE d.workspace_technical_key = $1
              AND d.doc_technical_key = $2
            """,
            wk,
            doc_uuid,
        )
        if head is None:
            return _text(errors.err(errors.NOT_FOUND, f"document '{doc_id}' introuvable"))
        current_version = head["current_version"]

        # Révision courante : forme historique du retour, enrichie de version/is_current.
        if want_version is None:
            unset = await _required_unset_slugs(conn, wk, doc_uuid)
            result: dict[str, object] = {
                "id": head["id"],
                "title": head["title"],
                "contenu": head["contenu"],
                "content_type": head["content_type"],
                "functional_type_slug": head["functional_type_slug"],
                "version": current_version,
                "is_current": True,
            }
            if unset:
                result["warnings"] = [
                    "propriété(s) obligatoire(s) non renseignée(s) : "
                    + ", ".join(unset)
                    + " — les renseigner avec set_property_value"
                ]
            return _text(result)

        # Lecture d'une révision antérieure : seuls titre et contenu sont versionnés.
        ver_row = await conn.fetchrow(
            "SELECT title, content FROM document_version "
            "WHERE document_ref = $1 AND version_number = $2",
            doc_uuid,
            want_version,
        )
        if ver_row is None:
            bounds = await conn.fetchrow(
                "SELECT min(version_number) AS lo, max(version_number) AS hi "
                "FROM document_version WHERE document_ref = $1",
                doc_uuid,
            )
            return _text(
                errors.err(
                    errors.VERSION_NOT_FOUND,
                    f"version {want_version} introuvable pour ce document",
                    available_min=bounds["lo"] if bounds else None,
                    available_max=bounds["hi"] if bounds else None,
                )
            )
    return _text(
        {
            "id": head["id"],
            "title": ver_row["title"],
            "contenu": ver_row["content"],
            # functional_type_slug n'est PAS versionné : état courant renvoyé tel quel.
            "functional_type_slug": head["functional_type_slug"],
            "version": want_version,
            "is_current": want_version == current_version,
            "note": (
                "Seuls le titre et le contenu sont versionnés ; functional_type_slug "
                "et les propriétés reflètent l'état courant."
            ),
        }
    )


async def _create_document(pool: asyncpg.Pool, args: dict[str, object]) -> list[TextContent]:
    from fastapi import HTTPException

    from docflow.documents import service as doc_svc
    from docflow.schemas.document import DocumentCreate

    ws_slug = str(args.get("workspace_slug", ""))
    block_slug = str(args.get("block_slug", ""))
    title = str(args.get("title", ""))
    contenu = str(args["contenu"]) if "contenu" in args else None
    type_slug = str(args["functional_type_slug"]) if "functional_type_slug" in args else None
    content_type = str(args["content_type"]) if "content_type" in args else None
    try:
        parent_id = uuid.UUID(str(args["parent_id"])) if args.get("parent_id") else None
    except ValueError:
        return _text(errors.err(errors.INVALID, "parent_id : UUID invalide"))
    # Le type fonctionnel est REQUIS, comme dans l'interface — qui désactive la
    # création tant qu'aucun type n'est choisi. L'écart entre les deux chemins
    # produisait des documents sans type, que rien ne contraignait ensuite :
    # `_validate_type_position` se retire pour eux, ils échappaient donc aussi à
    # la hiérarchie du bloc.
    #
    # Rupture de contrat ASSUMÉE (décision d'architecte du 2026-09-21) : un
    # appelant qui omettait le paramètre reçoit désormais un refus. Le message
    # doit donc suffire à se corriger seul — d'où les types admissibles nommés.
    if type_slug is None:
        try:
            admissibles = await doc_svc.allowed_types(pool, ws_slug, block_slug, parent_id)
        except HTTPException:
            admissibles = []
        return _text(
            errors.err(
                errors.FUNCTIONAL_TYPE_REQUIRED,
                "functional_type_slug est requis. Types admissibles à cette position : "
                + (", ".join(t["slug"] for t in admissibles) or "(aucun)")
                + ". Les lister aussi via get_block_type / list_blocks.",
                allowed=[t["slug"] for t in admissibles],
            )
        )

    raw_props = args.get("properties")
    properties: dict[str, str] | None = None
    if raw_props is not None:
        if not isinstance(raw_props, dict):
            return _text(errors.err(errors.INVALID, "properties : objet {slug: valeur} attendu"))
        properties = {str(k): str(v) for k, v in raw_props.items()}

    async with pool.acquire() as conn:
        block_id: uuid.UUID | None = await conn.fetchval(
            """
            SELECT db.id FROM data_block db
            JOIN workspace w ON w.workspace_technical_key = db.workspace_technical_key
            WHERE w.slug = $1 AND db.slug = $2
            """,
            ws_slug,
            block_slug,
        )
    if block_id is None:
        return _text(
            errors.err(
                errors.NOT_FOUND, f"bloc '{block_slug}' introuvable dans le workspace '{ws_slug}'"
            )
        )

    try:
        data = DocumentCreate(
            title=title,
            block_id=block_id,
            content=contenu,
            functional_type_slug=type_slug,
            content_type=content_type,
            parent_id=parent_id,
            properties=properties,
        )
        doc = await doc_svc.create_document(pool, ws_slug, data, author=_author_label())
    except HTTPException as e:
        return _text(errors.from_http(e.status_code, e.detail))

    # La version initiale est retournée : elle est directement utilisable comme
    # expected_version d'un update_document ultérieur (pas de relecture requise).
    return _text(
        {
            "created": True,
            "id": str(doc.doc_technical_key),
            "title": doc.title,
            "version": doc.version,
        }
    )


def _update_error(status_code: int, detail: object) -> dict[str, object]:
    """Traduit une HTTPException du service update_document en erreur MCP
    discriminable par un `code` machine (le client distingue conflit de version,
    document introuvable et refus de droits sans analyser un message)."""
    if status_code == 409 and isinstance(detail, dict):
        return errors.version_conflict(detail)
    return errors.from_http(status_code, detail)


async def _update_document(pool: asyncpg.Pool, args: dict[str, object]) -> list[TextContent]:
    from fastapi import HTTPException

    from docflow.documents import service as doc_svc
    from docflow.schemas.document import DocumentUpdate

    ws_slug = str(args.get("workspace_slug", ""))
    doc_id_str = str(args.get("doc_id", ""))
    title = str(args["title"]) if "title" in args else None
    contenu = str(args["contenu"]) if "contenu" in args else None
    ft_slug = str(args["functional_type_slug"]) if "functional_type_slug" in args else None

    if not title and contenu is None and ft_slug is None:
        return _text(
            errors.err(errors.INVALID, "au moins title, contenu ou functional_type_slug requis")
        )

    # Le type fonctionnel n'est PAS du contenu : il ne se versionne pas, et sa
    # pose seule n'exige donc aucune version attendue. Dès qu'on touche au titre
    # ou au corps, la concurrence optimiste reprend ses droits — pas d'écriture
    # aveugle, un conflit est un refus explicite.
    touches_content = title is not None or contenu is not None
    if touches_content and args.get("expected_version") is None:
        return _text(
            errors.err(
                errors.VERSION_REQUIRED,
                "expected_version obligatoire : lire la version courante via "
                "get_document (champ 'version') avant d'écrire.",
            )
        )
    try:
        expected_version = (
            int(str(args["expected_version"])) if args.get("expected_version") is not None else None
        )
    except (TypeError, ValueError):
        return _text(
            errors.err(
                errors.VERSION_REQUIRED,
                "expected_version doit être un entier (numéro de révision).",
            )
        )

    try:
        doc_id = uuid.UUID(doc_id_str)
    except ValueError:
        return _text(errors.err(errors.INVALID, "doc_id : UUID invalide"))

    # Ne renseigner que les champs réellement fournis : un champ omis reste
    # « unset » (exclude_unset l'exclut) pour que le service conserve sa valeur
    # courante au lieu de l'écraser à NULL.
    update_fields: dict[str, object] = {}
    if "title" in args:
        update_fields["title"] = title
    if "contenu" in args:
        update_fields["content"] = contenu
    if ft_slug is not None:
        update_fields["functional_type_slug"] = ft_slug

    try:
        data = DocumentUpdate(expected_version=expected_version, **update_fields)
        doc = await doc_svc.update_document(pool, ws_slug, doc_id, data, author=_author_label())
    except HTTPException as e:
        return _text(_update_error(e.status_code, e.detail))
    return _text({"updated": True, "title": doc.title, "version": doc.version})


async def _set_document_parent(pool: asyncpg.Pool, args: dict[str, object]) -> list[TextContent]:
    from fastapi import HTTPException

    from docflow.documents import service as doc_svc
    from docflow.schemas.document import DocumentUpdate

    ws_slug = str(args.get("workspace_slug", ""))
    try:
        doc_id = uuid.UUID(str(args.get("doc_id", "")))
        raw_parent = args.get("parent_id")
        parent_id = uuid.UUID(str(raw_parent)) if raw_parent else None
    except ValueError:
        return _text(errors.err(errors.INVALID, "doc_id / parent_id : UUID invalide"))
    ft_slug = str(args["functional_type_slug"]) if args.get("functional_type_slug") else None

    # parent_id est TOUJOURS posé explicitement (None = racine) ; le type ne
    # l'est que s'il est fourni — update_document valide la position combinée.
    data = (
        DocumentUpdate(parent_id=parent_id, functional_type_slug=ft_slug)
        if ft_slug is not None
        else DocumentUpdate(parent_id=parent_id)
    )
    try:
        doc = await doc_svc.update_document(pool, ws_slug, doc_id, data, author=_author_label())
    except HTTPException as e:
        return _text(errors.from_http(e.status_code, e.detail))

    return _text(
        {
            "updated": True,
            "id": str(doc.doc_technical_key),
            "parent_id": str(doc.parent_id) if doc.parent_id else None,
            "functional_type_slug": doc.functional_type_slug,
        }
    )


async def _delete_document(pool: asyncpg.Pool, args: dict[str, object]) -> list[TextContent]:
    from fastapi import HTTPException

    from docflow.documents import service as doc_svc
    from docflow.errors import DependentsConflictError

    ws_slug = str(args.get("workspace_slug", ""))
    try:
        doc_id = uuid.UUID(str(args.get("doc_id", "")))
    except ValueError:
        return _text(errors.err(errors.INVALID, "doc_id : UUID invalide"))
    confirm = as_bool(args.get("confirm"), default=False)

    # La garde vit dans le service, sous la transaction de suppression : la
    # compter ici en ferait de nouveau un TOCTOU (un enfant créé entre-temps
    # partirait en cascade sans confirmation).
    try:
        snapshot = await doc_svc.delete_document(pool, ws_slug, doc_id, confirm=confirm)
    except DependentsConflictError as e:
        # Pas une HTTPException : l'objet refusé a des dépendants, et la liste
        # est ce qui permet à l'appelant de décider quoi faire ensuite.
        return _text(errors.err(errors.CONFLICT, e.detail, dependents=e.dependents))
    except HTTPException as e:
        return _text(errors.from_http(e.status_code, e.detail))

    return _text({"deleted": True, **snapshot})


async def _sync_child_documents(pool: asyncpg.Pool, args: dict[str, object]) -> list[TextContent]:
    from fastapi import HTTPException

    from docflow.documents.sync import sync_child_documents

    ws_slug = str(args.get("workspace_slug", ""))
    child_type_slug = str(args.get("child_type_slug", ""))
    exhaustive = as_bool(args.get("exhaustive"), default=False)
    try:
        parent_id = uuid.UUID(str(args.get("parent_id", "")))
    except ValueError:
        return _text(errors.err(errors.INVALID, "parent_id : UUID invalide"))

    raw_items = args.get("items")
    if not isinstance(raw_items, list) or not all(isinstance(i, dict) for i in raw_items):
        return _text(errors.err(errors.INVALID, "items : liste d'objets attendue"))

    try:
        result = await sync_child_documents(
            pool, ws_slug, parent_id, child_type_slug, raw_items, exhaustive
        )
    except HTTPException as e:
        return _text(errors.from_http(e.status_code, e.detail))
    return _text(result)


async def _find_by_dedup_key(pool: asyncpg.Pool, args: dict[str, object]) -> list[TextContent]:
    from fastapi import HTTPException

    from docflow.documents.dedup import find_by_dedup_key

    ws_slug = str(args.get("workspace_slug", ""))
    text = str(args.get("text", ""))
    try:
        result = await find_by_dedup_key(pool, ws_slug, text)
    except HTTPException as e:
        return _text(errors.from_http(e.status_code, e.detail))
    return _text(result)


async def _set_dedup_key(pool: asyncpg.Pool, args: dict[str, object]) -> list[TextContent]:
    from fastapi import HTTPException

    from docflow.documents.dedup import set_dedup_key

    ws_slug = str(args.get("workspace_slug", ""))
    try:
        doc_id = uuid.UUID(str(args.get("doc_id", "")))
    except ValueError:
        return _text(errors.err(errors.INVALID, "doc_id : UUID invalide"))
    raw_text = args.get("text")
    text = str(raw_text) if raw_text is not None else None
    try:
        result = await set_dedup_key(pool, ws_slug, doc_id, text)
    except HTTPException as e:
        return _text(errors.from_http(e.status_code, e.detail))
    return _text(result)


async def _workspace_exists(pool: asyncpg.Pool, ws_slug: str) -> list[TextContent]:
    exists: object | None = await pool.fetchval("SELECT 1 FROM workspace WHERE slug = $1", ws_slug)
    return _text({"exists": exists is not None})


async def _block_exists(pool: asyncpg.Pool, ws_slug: str, block_slug: str) -> list[TextContent]:
    exists: object | None = await pool.fetchval(
        """
        SELECT 1 FROM data_block b
        JOIN workspace w ON w.workspace_technical_key = b.workspace_technical_key
        WHERE w.slug = $1 AND b.slug = $2
        """,
        ws_slug,
        block_slug,
    )
    return _text({"exists": exists is not None})


async def _get_block_type(pool: asyncpg.Pool, ws_slug: str, block_slug: str) -> list[TextContent]:
    row = await pool.fetchrow(
        """
        SELECT ft.slug AS functional_type_slug, ft.label AS functional_type_label
        FROM data_block b
        JOIN workspace w ON w.workspace_technical_key = b.workspace_technical_key
        JOIN functional_type ft ON ft.id = b.functional_type_ref
        WHERE w.slug = $1 AND b.slug = $2
        """,
        ws_slug,
        block_slug,
    )
    if row is None:
        return _text(
            errors.err(
                errors.NOT_FOUND, f"bloc '{block_slug}' introuvable dans le workspace '{ws_slug}'"
            )
        )
    return _text(dict(row))


async def _list_property_values(pool: asyncpg.Pool, ws_slug: str, doc_id: str) -> list[TextContent]:
    try:
        doc_uuid = uuid.UUID(doc_id)
    except ValueError:
        return _text(errors.err(errors.INVALID, "doc_id : UUID invalide"))
    async with pool.acquire() as conn:
        try:
            wk = await _require_workspace(conn, ws_slug)
        except ValueError as e:
            return _text(errors.err(errors.NOT_FOUND, e))
        rows = await conn.fetch(
            """
            SELECT pd.slug AS prop_slug, pd.label, pd.type, pd.required,
                   -- 0 quand rien n'a été posé : c'est l'expected_version d'une
                   -- première écriture, la valeur lue se repasse telle quelle.
                   COALESCE(pv.version, 0) AS version,
                   pvv.value,
                   pav.slug AS allowed_value_slug, pav.label AS allowed_value_label
            FROM properties_defs pd
            JOIN functional_type ft ON ft.id = pd.functional_type_ref
            JOIN document d ON d.functional_type_ref = ft.id
                           AND d.workspace_technical_key = $1
                           AND d.doc_technical_key = $2
            LEFT JOIN properties_values pv ON pv.property_def_ref = pd.id
                                          AND pv.document_ref = d.doc_technical_key
            LEFT JOIN properties_value_version pvv
                   ON pvv.property_value_ref = pv.id
                  AND pvv.version_number = pv.version
            LEFT JOIN properties_allowed_values pav ON pav.id = pvv.allowed_value_ref
            ORDER BY pd.slug
            """,
            wk,
            doc_uuid,
        )
        # Ensemble COMPLET des valeurs autorisées par propriété restricted_list du
        # type du document (pas seulement la valeur courante) : un agent peut ainsi
        # découvrir les slugs cibles de set_property_value sans deviner.
        av_rows = await conn.fetch(
            """
            SELECT pd.slug AS prop_slug, pav.slug AS av_slug, pav.label AS av_label
            FROM properties_defs pd
            JOIN functional_type ft ON ft.id = pd.functional_type_ref
            JOIN document d ON d.functional_type_ref = ft.id
                           AND d.workspace_technical_key = $1
                           AND d.doc_technical_key = $2
            JOIN properties_allowed_values pav ON pav.property_def_ref = pd.id
            WHERE pd.type = 'restricted_list'
            ORDER BY pd.slug, pav.position, pav.created_at
            """,
            wk,
            doc_uuid,
        )
    allowed_by_prop: dict[str, list[dict[str, str]]] = {}
    for r in av_rows:
        allowed_by_prop.setdefault(r["prop_slug"], []).append(
            {"slug": r["av_slug"], "label": r["av_label"]}
        )
    result: list[dict[str, object]] = []
    for r in rows:
        entry = dict(r)
        if entry["type"] == "restricted_list":
            entry["allowed_values"] = allowed_by_prop.get(r["prop_slug"], [])
        result.append(entry)
    return _text(result)


async def _get_property_value(
    pool: asyncpg.Pool, ws_slug: str, doc_id: str, prop_slug: str
) -> list[TextContent]:
    try:
        doc_uuid = uuid.UUID(doc_id)
    except ValueError:
        return _text(errors.err(errors.INVALID, "doc_id : UUID invalide"))
    async with pool.acquire() as conn:
        try:
            wk = await _require_workspace(conn, ws_slug)
        except ValueError as e:
            return _text(errors.err(errors.NOT_FOUND, e))
        row = await conn.fetchrow(
            """
            SELECT pd.slug AS prop_slug, pd.label, pd.type, pd.required,
                   -- 0 quand rien n'a été posé : c'est l'expected_version d'une
                   -- première écriture, la valeur lue se repasse telle quelle.
                   COALESCE(pv.version, 0) AS version,
                   pvv.value,
                   pav.slug AS allowed_value_slug, pav.label AS allowed_value_label
            FROM properties_defs pd
            JOIN functional_type ft ON ft.id = pd.functional_type_ref
            JOIN document d ON d.functional_type_ref = ft.id
                           AND d.workspace_technical_key = $1
                           AND d.doc_technical_key = $2
            LEFT JOIN properties_values pv ON pv.property_def_ref = pd.id
                                          AND pv.document_ref = d.doc_technical_key
            LEFT JOIN properties_value_version pvv
                   ON pvv.property_value_ref = pv.id
                  AND pvv.version_number = pv.version
            LEFT JOIN properties_allowed_values pav ON pav.id = pvv.allowed_value_ref
            WHERE pd.slug = $3
            """,
            wk,
            doc_uuid,
            prop_slug,
        )
    if row is None:
        return _text(
            errors.err(errors.NOT_FOUND, f"propriété '{prop_slug}' introuvable sur ce document")
        )
    return _text(dict(row))


async def _set_property_value(pool: asyncpg.Pool, args: dict[str, object]) -> list[TextContent]:
    from fastapi import HTTPException

    from docflow.documents import service as doc_svc
    from docflow.schemas.property_value import PropertyValueSet

    ws_slug = str(args.get("workspace_slug", ""))
    doc_id_str = str(args.get("doc_id", ""))
    prop_slug = str(args.get("prop_slug", ""))
    value = str(args["value"]) if "value" in args else None
    allowed_value_slug = str(args["allowed_value_slug"]) if "allowed_value_slug" in args else None
    expected_version = int(str(args.get("expected_version", 0)))

    try:
        doc_id = uuid.UUID(doc_id_str)
    except ValueError:
        return _text(errors.err(errors.INVALID, "doc_id : UUID invalide"))

    data = PropertyValueSet(
        value=value, allowed_value_slug=allowed_value_slug, expected_version=expected_version
    )
    try:
        out = await doc_svc.set_property_value(pool, ws_slug, doc_id, prop_slug, data)
    except HTTPException as e:
        if e.status_code == 409 and isinstance(e.detail, dict) and "version" in e.detail:
            # Le service ne pose que l'état courant ; la phrase par défaut (« état
            # incompatible ») faisait chercher une garde de transition de statut.
            # Code `conflict` gardé : des clients branchent déjà dessus.
            return _text(
                errors.err(
                    errors.CONFLICT,
                    f"expected_version ({expected_version}) n'est pas la version courante "
                    f"de cette valeur ({e.detail['version']}) : relire avec "
                    "list_property_values, puis réécrire avec la version lue",
                    **e.detail,
                )
            )
        return _text(errors.from_http(e.status_code, e.detail))
    return _text({"updated": True, "prop_slug": out.prop_slug})


async def _list_templates() -> list[TextContent]:
    from docflow.templates import catalog
    from docflow.templates.inheritance import resolve

    result = []
    for yaml_file, tpl in catalog.iter_templates():
        try:
            resolved = resolve(tpl)
        except Exception:
            log.warning("mcp_template_load_error", file=yaml_file.name, exc_info=True)
            continue
        result.append(
            {
                "template": tpl.template,
                "label": tpl.label,
                "version": tpl.version,
                "type_slugs": [r.slug for r in resolved],
                "list_views": tpl.list_views,
            }
        )
    return _text(result)


async def _export_template(template_slug: str) -> list[TextContent]:
    """Export aplati (héritage résolu) d'un template global et de ses vues — même
    payload que le REST (`envelope.export_payload`)."""
    from docflow.templates import catalog
    from docflow.templates.bundle import TemplateViewError
    from docflow.templates.envelope import export_payload
    from docflow.templates.inheritance import resolve

    try:
        bundle = catalog.find_bundle(template_slug)
        resolved = resolve(bundle.template)
    except TemplateViewError as e:  # AVANT ValueError, dont elle hérite
        return _text(errors.err(errors.INVALID, e, file=e.file, issues=e.issues))
    except ValueError as e:
        return _text(errors.err(errors.NOT_FOUND, e))
    except Exception as e:  # héritage incohérent → message explicite
        return _text(errors.err(errors.INVALID, f"template non résolvable : {e}"))
    return _text(export_payload(bundle, resolved))


async def _get_template_yaml(template_slug: str) -> list[TextContent]:
    """Définition YAML source (héritage non résolu) d'un template global et ses vues."""
    from docflow.templates import catalog
    from docflow.templates.bundle import TemplateViewError
    from docflow.templates.envelope import TemplateInputError, source_payload

    try:
        yaml_file = catalog.find_template_file(template_slug)
    except ValueError as e:
        return _text(errors.err(errors.NOT_FOUND, e))
    try:
        payload = source_payload(yaml_file)
    except (TemplateViewError, TemplateInputError) as e:
        # Le template existe mais ne se lit pas (slug hors règle de chemin, YAML
        # devenu invalide) : même refus que le 422 du REST `/source`.
        return _text(errors.err(errors.INVALID, e))
    return _text(payload)


async def _create_workspace(pool: asyncpg.Pool, args: dict[str, object]) -> list[TextContent]:
    from fastapi import HTTPException
    from pydantic import ValidationError

    from docflow.schemas.workspace import WorkspaceCreate
    from docflow.workspaces import service as ws_svc

    ws_slug = str(args.get("slug", ""))
    label = str(args.get("label", ""))
    description = str(args["description"]) if "description" in args else None

    try:
        data = WorkspaceCreate(slug=ws_slug, label=label, description=description)
        # Estampillage OBO : le workspace est attribué à l'utilisateur AGISSANT
        # (l'humain si l'OBO du portail l'a résolu, sinon l'identité de la clé).
        result = await ws_svc.create_workspace(pool, data, owner_id=acting_identity().id)
    except ValidationError as e:
        return _text(
            errors.err(errors.INVALID, "arguments invalides", issues=e.errors(include_url=False))
        )
    except HTTPException as e:
        return _text(errors.from_http(e.status_code, e.detail))

    return _text(
        {
            "created": True,
            "slug": result.slug,
            "label": result.label,
            "workspace_technical_key": str(result.workspace_technical_key),
        }
    )


async def _import_template(pool: asyncpg.Pool, args: dict[str, object]) -> list[TextContent]:
    from pydantic import ValidationError

    from docflow.templates import catalog
    from docflow.templates.bundle import TemplateViewError
    from docflow.templates.importer import (
        ConcurrentImportError,
        ImportConflictError,
        MissingTemplateDependencyError,
        VersionConflictError,
        run_import,
    )
    from docflow.templates.list_view_plan import ListViewDecisionError
    from docflow.templates.list_view_schemas import (
        DECISIONS_ADAPTER,
        decision_error_fields,
        plan_json,
    )

    ws_slug = str(args.get("workspace_slug", ""))
    template_slug = str(args.get("template_slug", ""))
    dry_run = as_bool(args.get("dry_run"), default=False)
    require = as_bool(args.get("require_list_view_decisions"), default=False)
    try:
        decisions = DECISIONS_ADAPTER.validate_python(args.get("list_view_decisions") or {})
    except ValidationError as e:
        return _text(
            errors.err(
                errors.INVALID,
                "list_view_decisions invalide",
                issues=e.errors(include_url=False),
            )
        )

    try:
        bundle = catalog.find_bundle(template_slug)  # le template et ses vues (T5)
        report = await run_import(
            pool,
            ws_slug,
            bundle.template,
            dry_run=dry_run,
            views=bundle.views,
            list_view_decisions=decisions,
            require_list_view_decisions=require,
        )
    except TemplateViewError as e:
        # AVANT `except ValueError` (dont elle hérite) : le template existe, c'est
        # une de ses vues qu'il faut corriger — pas un « introuvable ».
        return _text(errors.err(errors.INVALID, e, file=e.file, issues=e.issues))
    except ListViewDecisionError as e:  # même contrat que le corps 422 du REST
        return _text(errors.err(errors.INVALID, e, **decision_error_fields(e)))
    except (VersionConflictError, ConcurrentImportError) as e:
        return _text(errors.err(errors.CONFLICT, e))
    except ImportConflictError as e:
        conflicts = [{"path": i.path, "detail": i.detail} for i in e.diff.conflicts]
        return _text(errors.err(errors.CONFLICT, "conflits bloquants", conflicts=conflicts))
    except MissingTemplateDependencyError as e:
        # AVANT le `except ValueError` : cette exception en hérite, et y tomber
        # rendrait « not_found », c'est-à-dire « template introuvable » — alors
        # que le template existe et que ce sont ses dépendances qui manquent.
        # Distinguer les deux est tout l'objet de 9190e1af ; le perdre ici
        # annulerait le bénéfice côté MCP.
        return _text(errors.err(errors.CONFLICT, e, missing_templates=e.missing))
    except ValueError as e:
        return _text(errors.err(errors.NOT_FOUND, e))

    return _text(
        {
            "applied": report.applied,
            "no_op": report.no_op,
            "dry_run": report.dry_run,
            "adds": len(report.diff.adds),
            "soft_updates": len(report.diff.soft_updates),
            "list_view_plan": plan_json(report.list_view_plan),
        }
    )


async def _create_block(pool: asyncpg.Pool, args: dict[str, object]) -> list[TextContent]:
    from fastapi import HTTPException
    from pydantic import ValidationError

    from docflow.blocks import service as block_svc
    from docflow.schemas.block import DataBlockCreate

    ws_slug = str(args.get("workspace_slug", ""))
    blk_slug = str(args.get("slug", ""))
    label = str(args.get("label", ""))
    type_slug = str(args.get("functional_type_slug", ""))
    parent_slug = str(args["parent_slug"]) if "parent_slug" in args else None
    template_slug = str(args["template_slug"]) if "template_slug" in args else None

    # L'auto-import du template vit désormais dans le service (parité REST/MCP,
    # transaction commune import+création) — plus de logique d'import ici.
    try:
        data = DataBlockCreate(
            slug=blk_slug,
            label=label,
            functional_type_slug=type_slug,
            parent_slug=parent_slug,
            template_slug=template_slug,
        )
        result = await block_svc.create_block(pool, ws_slug, data)
    except ValidationError as e:
        return _text(
            errors.err(errors.INVALID, "arguments invalides", issues=e.errors(include_url=False))
        )
    except HTTPException as e:
        return _text(errors.from_http(e.status_code, e.detail))

    return _text(
        {
            "created": True,
            "id": str(result.id),
            "slug": result.slug,
            "label": result.label,
            "workspace_slug": result.workspace_slug,
            "functional_type_slug": result.functional_type_slug,
        }
    )


async def _list_blocks(pool: asyncpg.Pool, ws_slug: str) -> list[TextContent]:
    from fastapi import HTTPException

    from docflow.blocks import service as block_svc

    try:
        blocks = await block_svc.list_blocks(pool, ws_slug)
    except HTTPException as e:
        return _text(errors.from_http(e.status_code, e.detail))
    return _text(
        [
            {
                "slug": b.slug,
                "label": b.label,
                "functional_type_slug": b.functional_type_slug,
                "parent_slug": b.parent_slug,
                "exposed": b.exposed,
            }
            for b in blocks
        ]
    )


async def _delete_block(pool: asyncpg.Pool, args: dict[str, object]) -> list[TextContent]:
    from fastapi import HTTPException

    from docflow.blocks import service as block_svc
    from docflow.errors import DependentsConflictError

    ws_slug = str(args.get("workspace_slug", ""))
    block_slug = str(args.get("block_slug", ""))
    confirm = as_bool(args.get("confirm"), default=False)

    # Décompte préalable pour un message explicite (miroir de _delete_document).
    try:
        counts = await block_svc.count_block_dependents(pool, ws_slug, block_slug)
    except HTTPException as e:
        return _text(errors.from_http(e.status_code, e.detail))

    dependents = counts["child_blocks"] + counts["documents"]
    if dependents > 0 and not confirm:
        return _text(
            errors.err(
                errors.CONFLICT,
                f"la suppression du bloc '{block_slug}' détruirait en cascade "
                f"{counts['child_blocks']} bloc(s) enfant(s) et "
                f"{counts['documents']} document(s) (valeurs et historique compris) ; "
                "rappeler avec confirm=true pour confirmer",
                child_blocks=counts["child_blocks"],
                documents=counts["documents"],
                dependents=dependents,
            )
        )

    try:
        await block_svc.delete_block(pool, ws_slug, block_slug, confirm=confirm)
    except DependentsConflictError as e:
        # Pas une HTTPException : l'objet refusé a des dépendants, et la liste
        # est ce qui permet à l'appelant de décider quoi faire ensuite.
        return _text(errors.err(errors.CONFLICT, e.detail, dependents=e.dependents))
    except HTTPException as e:
        return _text(errors.from_http(e.status_code, e.detail))

    return _text({"deleted": True, "block_slug": block_slug})


async def _list_block_properties(
    pool: asyncpg.Pool, ws_slug: str, block_slug: str
) -> list[TextContent]:
    from fastapi import HTTPException

    from docflow.blocks.introspection import list_block_properties

    try:
        out = await list_block_properties(pool, ws_slug, block_slug)
    except HTTPException as e:
        return _text(errors.from_http(e.status_code, e.detail))
    return _text(out.model_dump())


def _pagination_args(args: dict[str, object]) -> tuple[int, int]:
    from docflow.documents.block_query import DEFAULT_PAGE_SIZE

    page = int(str(args.get("page", 1)))
    page_size = int(str(args.get("page_size", DEFAULT_PAGE_SIZE)))
    return page, page_size


async def _list_block_objects(pool: asyncpg.Pool, args: dict[str, object]) -> list[TextContent]:
    from fastapi import HTTPException

    from docflow.documents.block_query import list_block_objects

    try:
        page, page_size = _pagination_args(args)
    except ValueError:
        return _text(errors.err(errors.INVALID, "page / page_size : entier invalide"))
    try:
        out = await list_block_objects(
            pool,
            str(args.get("workspace_slug", "")),
            str(args.get("block_slug", "")),
            page,
            page_size,
        )
    except HTTPException as e:
        return _text(errors.from_http(e.status_code, e.detail))
    return _text(out.model_dump())


async def _list_block_tree(pool: asyncpg.Pool, args: dict[str, object]) -> list[TextContent]:
    from typing import cast

    from fastapi import HTTPException

    from docflow.documents.block_tree import (
        TREE_DEFAULT_PAGE_SIZE,
        TREE_SORT_DIRS,
        TREE_SORT_KEYS,
        TreeSortDir,
        TreeSortKey,
        list_block_tree,
    )

    page = int(str(args.get("page", 1)))
    page_size = int(str(args.get("page_size", TREE_DEFAULT_PAGE_SIZE)))
    # Refus explicite d'une valeur de tri inconnue. Les deux autres issues sont
    # mauvaises : laisser la valeur atteindre la whitelist du moteur lève un
    # KeyError (500), et l'ignorer ferait lire un ordre arbitraire à un appelant
    # qui croit avoir trié.
    sort_key = str(args.get("sort_key", "title"))
    if sort_key not in TREE_SORT_KEYS:
        accepted = ", ".join(TREE_SORT_KEYS)
        return _text(
            errors.err(errors.INVALID, f"sort_key '{sort_key}' inconnu ; accepté : {accepted}")
        )
    sort_dir = str(args.get("sort_dir", "asc"))
    if sort_dir not in TREE_SORT_DIRS:
        accepted = ", ".join(TREE_SORT_DIRS)
        return _text(
            errors.err(errors.INVALID, f"sort_dir '{sort_dir}' inconnu ; accepté : {accepted}")
        )
    try:
        out = await list_block_tree(
            pool,
            str(args.get("workspace_slug", "")),
            str(args.get("block_slug", "")),
            page,
            page_size,
            cast(TreeSortKey, sort_key),
            cast(TreeSortDir, sort_dir),
        )
    except HTTPException as e:
        return _text(errors.from_http(e.status_code, e.detail))
    return _text(out.model_dump())


async def _list_block_views(pool: asyncpg.Pool, args: dict[str, object]) -> list[TextContent]:
    from fastapi import HTTPException

    from docflow.list_views.service import list_block_views

    try:
        out = await list_block_views(
            pool, str(args.get("workspace_slug", "")), str(args.get("block_slug", ""))
        )
    except HTTPException as e:
        return _text(errors.from_http(e.status_code, e.detail))
    return _text([v.model_dump() for v in out])


async def _create_list_view(pool: asyncpg.Pool, args: dict[str, object]) -> list[TextContent]:
    from fastapi import HTTPException
    from pydantic import ValidationError

    from docflow.list_views.service import ListViewCreate, create_block_view

    try:
        body = ListViewCreate(
            title=str(args.get("title", "")),
            slug=str(args["slug"]) if args.get("slug") else None,
            content=str(args.get("content", "")),
        )
    except ValidationError as e:
        return _text(errors.err(errors.INVALID, str(e)))
    try:
        out = await create_block_view(
            pool,
            str(args.get("workspace_slug", "")),
            str(args.get("block_slug", "")),
            body,
            None,
        )
    except HTTPException as e:
        return _text(errors.from_http(e.status_code, e.detail))
    return _text(out.model_dump())


async def _query_documents(pool: asyncpg.Pool, args: dict[str, object]) -> list[TextContent]:
    from fastapi import HTTPException
    from pydantic import ValidationError

    from docflow.documents.block_query import query_documents
    from docflow.schemas.query import FilterClause, QuerySpec, SortKey

    ws = str(args.get("workspace_slug", ""))
    block = str(args.get("block_slug", ""))
    try:
        page, page_size = _pagination_args(args)
    except ValueError:
        return _text(errors.err(errors.INVALID, "page / page_size : entier invalide"))

    clauses: list[FilterClause] = []
    try:
        # Rétro-compatibilité : filters = {prop: valeur} → égalité.
        raw_filters = args.get("filters")
        if isinstance(raw_filters, dict):
            clauses += [
                FilterClause(prop=str(k), op="eq", value=str(v)) for k, v in raw_filters.items()
            ]
        # Forme riche : where = [{prop, op, value|values}].
        raw_where = args.get("where")
        if isinstance(raw_where, list):
            clauses += [FilterClause(**w) for w in raw_where if isinstance(w, dict)]
        raw_sort = args.get("sort")
        sort = (
            [SortKey(**s) for s in raw_sort if isinstance(s, dict)]
            if isinstance(raw_sort, list)
            else []
        )
        projection = args.get("projection")
        type_slugs = args.get("type_slugs")
        content_types = args.get("content_types")
        raw_parent = args.get("parent_id")
        spec = QuerySpec(
            workspace_slug=ws,
            block_slug=block,
            type_slugs=type_slugs if isinstance(type_slugs, list) else None,
            content_types=content_types if isinstance(content_types, list) else None,
            filters=clauses,
            sort=sort,
            projection=projection if isinstance(projection, list) else None,
            # Transmis tel quel : c'est pydantic qui valide la forme UUID, et son
            # refus remonte par le `except ValidationError` ci-dessous. Convertir
            # ici avalerait l'erreur et rendrait une page non filtrée.
            parent_id=raw_parent if raw_parent is not None else None,
            page=page,
            page_size=page_size,
        )
    except ValidationError as e:
        return _text(errors.err(errors.INVALID, f"QuerySpec invalide : {e}"))

    try:
        out = await query_documents(pool, ws, spec)
    except HTTPException as e:
        return _text(errors.from_http(e.status_code, e.detail))
    return _text(out.model_dump())


async def _create_api_profile(pool: asyncpg.Pool, args: dict[str, object]) -> list[TextContent]:
    from fastapi import HTTPException

    from docflow.apikeys import service as ak_svc
    from docflow.apikeys.schemas import ApiProfileCreate, ApiProfileScopeIn

    name = str(args.get("name", ""))
    ws_slug = str(args.get("workspace_slug", ""))
    read_only = as_bool(args.get("read_only"), default=True)
    description = str(args["description"]) if "description" in args else None

    # Le profil est rattaché à l'identité authentifiée de la session MCP —
    # jamais au premier superadmin système (alignement sur le parcours REST,
    # qui scope les clés à owner_id = l'appelant).
    owner_id = _require_identity().id

    try:
        profile = await ak_svc.create_profile_with_scopes(
            pool,
            owner_id,
            ApiProfileCreate(name=name, description=description, is_admin=False),
            [ApiProfileScopeIn(workspace_slug=ws_slug, block_slug=None, read_only=read_only)],
        )
    except HTTPException as e:
        return _text(errors.from_http(e.status_code, e.detail))

    return _text(
        {
            "created": True,
            "profile_id": str(profile.id),
            "name": profile.name,
            "workspace_slug": ws_slug,
            "read_only": read_only,
        }
    )


async def _generate_api_key(pool: asyncpg.Pool, args: dict[str, object]) -> list[TextContent]:
    from fastapi import HTTPException

    from docflow.apikeys import service as ak_svc
    from docflow.apikeys.schemas import ApiKeyCreate

    profile_id_str = str(args.get("profile_id", ""))
    label = str(args.get("label", ""))

    # Clé rattachée à l'appelant authentifié ; generate_key filtre déjà par
    # owner_id, donc un profil d'un autre utilisateur n'est pas exploitable.
    owner_id = _require_identity().id

    try:
        created = await ak_svc.generate_key(
            pool,
            owner_id,
            ApiKeyCreate(profile_id=uuid.UUID(profile_id_str), label=label),
        )
    except HTTPException as e:
        return _text(errors.from_http(e.status_code, e.detail))

    return _text(
        {
            "key": created.key,
            "key_prefix": created.key_prefix,
            "profile_name": created.profile_name,
            "label": created.label,
        }
    )


async def _find_referencing_documents(
    pool: asyncpg.Pool, args: dict[str, object]
) -> list[TextContent]:
    from fastapi import HTTPException

    from docflow.references import service as ref_svc

    ws_slug = str(args.get("workspace_slug", ""))
    try:
        doc_id = uuid.UUID(str(args.get("doc_id", "")))
    except ValueError:
        return _text(errors.err(errors.INVALID, "doc_id : UUID invalide"))
    try:
        result = await ref_svc.find_referencing_documents(pool, ws_slug, doc_id)
    except HTTPException as e:
        return _text(errors.from_http(e.status_code, e.detail))
    return _text(result)


async def _search_documents(pool: asyncpg.Pool, args: dict[str, object]) -> list[TextContent]:
    """Recherche plein-texte cross-workspace, bornée aux droits de l'identité."""
    from docflow.references import service as ref_svc

    q = str(args.get("q", "")).strip()
    if not q:
        return _text(errors.err(errors.INVALID, "q requis (terme non vide)"))
    raw_limit = args.get("limit", 10)
    limit = raw_limit if isinstance(raw_limit, int) and not isinstance(raw_limit, bool) else 10
    limit = max(1, min(50, limit))

    allowed = await accessible_workspace_slugs(pool, require_identity())
    # Outil cross-workspace : sans argument `workspace_slug`, il ne peut pas passer
    # par `_WS_TOOLS` (dont le contrôle porte sur cet argument et refuserait tout).
    # Le périmètre de la clé API s'applique donc ici, en intersection avec l'accès
    # utilisateur — même composition que `_list_workspaces`. None = superadmin (tout).
    session = current_session()
    if session is not None and not session.unrestricted:
        assert session.api_key_scopes is not None
        key_allowed = allowed_workspace_slugs(session.api_key_scopes)
        allowed = key_allowed if allowed is None else allowed & key_allowed
    results = await ref_svc.search_documents_global(pool, q, limit, allowed_ws=allowed)
    return _text([r.model_dump(mode="json") for r in results])


async def _list_workspace_members(pool: asyncpg.Pool, args: dict[str, object]) -> list[TextContent]:
    from fastapi import HTTPException

    from docflow.workspaces import members

    try:
        out = await members.list_members(pool, str(args.get("workspace_slug", "")))
    except HTTPException as e:
        return _text(errors.from_http(e.status_code, e.detail))
    return _text(out)


async def _add_workspace_member(pool: asyncpg.Pool, args: dict[str, object]) -> list[TextContent]:
    from fastapi import HTTPException

    from docflow.workspaces import members

    role = str(args["role"]) if args.get("role") else "member"
    try:
        # Contrôle de droits (owner/superadmin) → porteur de la clé, pas l'acteur OBO.
        out = await members.add_member(
            pool,
            str(args.get("workspace_slug", "")),
            str(args.get("member_email", "")),
            role,
            require_identity(),
        )
    except HTTPException as e:
        return _text(errors.from_http(e.status_code, e.detail))
    return _text(out)


async def _remove_workspace_member(
    pool: asyncpg.Pool, args: dict[str, object]
) -> list[TextContent]:
    from fastapi import HTTPException

    from docflow.workspaces import members

    try:
        # Contrôle de droits (owner/superadmin) → porteur de la clé, pas l'acteur OBO.
        out = await members.remove_member(
            pool,
            str(args.get("workspace_slug", "")),
            str(args.get("member_email", "")),
            require_identity(),
        )
    except HTTPException as e:
        return _text(errors.from_http(e.status_code, e.detail))
    return _text(out)
