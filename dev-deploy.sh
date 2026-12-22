#!/usr/bin/env bash
# dev-deploy.sh — Redéploiement de docflow sur la VM de test.
# À exécuter à la racine du repo, en root : sudo ./dev-deploy.sh [BRANCH]
# Idempotent : peut être relancé sans danger.
#
# /data/.env est initialisé par copie de deploy/.env.example, puis réparé
# clé par clé : chaque secret manquant OU VIDE est régénéré individuellement
# (un .env partiel est complété, jamais ignoré ni écrasé).
#
# Usage :
#   sudo ./dev-deploy.sh [BRANCH]
#   ex : sudo ./dev-deploy.sh dev
#
# Reset du mot de passe d'un compte admin (stack déjà démarrée, aucune
# synchro git ni rebuild). Email et mot de passe fournis par l'appelant —
# le script n'en génère ni n'en affiche jamais :
#   sudo ./dev-deploy.sh --reset EMAIL PASSWORD
#
# Purge complète de la base (irréversible sans backup — TOUTES les données
# sont perdues : workspaces, documents, comptes). Confirmation littérale
# obligatoire :
#   sudo ./dev-deploy.sh --prune CONFIRM

set -euo pipefail
IFS=$'\n\t'

# Tout le script vit dans main() : bash parse le fichier entier avant de
# l'exécuter, ce qui rend la synchro git de l'étape 1 inoffensive même
# quand elle remplace ce fichier pendant l'exécution.
main() {
    local APP_DIR="${APP_DIR:-/opt/docflow}"
    local DATA_ROOT="${DATA_ROOT:-/data}"
    local ENV_FILE="${DATA_ROOT}/.env"
    local PG_PASSWORD_FILE="${DATA_ROOT}/pg_password.txt"
    local COMPOSE_FILE="deploy/docker-compose.yml"

    # ─── Arguments ────────────────────────────────────────────────────────────
    local TARGET_BRANCH=""
    local MODE=""   # "" | "reset" | "prune" — mutuellement exclusifs
    local RESET_EMAIL=""
    local RESET_PASSWORD=""
    local PRUNE_CONFIRM=""
    local arg
    for arg in "$@"; do
        case "$arg" in
            --reset)
                if [[ -n "$MODE" ]]; then
                    echo "ERREUR : --reset et --prune sont exclusifs." >&2; exit 1
                fi
                MODE="reset" ;;
            --prune)
                if [[ -n "$MODE" ]]; then
                    echo "ERREUR : --reset et --prune sont exclusifs." >&2; exit 1
                fi
                MODE="prune" ;;
            --*) echo "ERREUR : flag inconnu : $arg" >&2; exit 1 ;;
            *)
                case "$MODE" in
                    reset)
                        if [[ -z "$RESET_EMAIL" ]]; then
                            RESET_EMAIL="$arg"
                        elif [[ -z "$RESET_PASSWORD" ]]; then
                            RESET_PASSWORD="$arg"
                        else
                            echo "ERREUR : trop d'arguments pour --reset (attendu : EMAIL PASSWORD)." >&2
                            exit 1
                        fi
                        ;;
                    prune)
                        if [[ -z "$PRUNE_CONFIRM" ]]; then
                            PRUNE_CONFIRM="$arg"
                        else
                            echo "ERREUR : trop d'arguments pour --prune (attendu : CONFIRM)." >&2
                            exit 1
                        fi
                        ;;
                    *)
                        if [[ -n "$TARGET_BRANCH" ]]; then
                            echo "ERREUR : plusieurs branches passées en argument." >&2; exit 1
                        fi
                        TARGET_BRANCH="$arg"
                        ;;
                esac
                ;;
        esac
    done

    if [[ "$(id -u)" -ne 0 ]]; then
        echo "ERREUR : ce script doit être exécuté en root (sudo ./dev-deploy.sh)." >&2
        exit 1
    fi

    cd "$APP_DIR"

    if [[ "$MODE" == "reset" ]]; then
        if [[ -z "$RESET_EMAIL" || -z "$RESET_PASSWORD" ]]; then
            echo "ERREUR : usage : sudo ./dev-deploy.sh --reset EMAIL PASSWORD" >&2
            exit 1
        fi
        reset_admin_password "$COMPOSE_FILE" "$RESET_EMAIL" "$RESET_PASSWORD"
        return 0
    fi

    if [[ "$MODE" == "prune" ]]; then
        if [[ "$PRUNE_CONFIRM" != "CONFIRM" ]]; then
            echo "ERREUR : usage : sudo ./dev-deploy.sh --prune CONFIRM" >&2
            echo "  Purge IRRÉVERSIBLE de toutes les données (workspaces, documents, comptes)." >&2
            echo "  Le mot CONFIRM doit être tapé littéralement — pas de raccourci." >&2
            exit 1
        fi
        prune_database "$COMPOSE_FILE"
        return 0
    fi

    # ─── 1) Git sync ──────────────────────────────────────────────────────────
    # git pull --ff-only : affiche le diffstat des fichiers mis à jour (visuel
    # d'un pull). Le script vit entièrement dans main() — bash a déjà parsé le
    # fichier, donc le remplacer pendant l'exécution reste sans effet. Le
    # fast-forward échoue franchement si l'arbre a divergé (préférable à un
    # écrasement silencieux).
    if [[ -n "$TARGET_BRANCH" ]]; then
        echo "==> [1/4] Sync vers ${TARGET_BRANCH}..."
        git fetch origin
        git checkout "$TARGET_BRANCH"
        git pull --ff-only origin "${TARGET_BRANCH}"
    else
        local CURRENT
        CURRENT="$(git branch --show-current)"
        echo "==> [1/4] Sync (${CURRENT})..."
        git pull --ff-only origin "${CURRENT}"
    fi

    # ─── 2) Initialisation + réparation de /data ──────────────────────────────
    echo ""
    echo "==> [2/4] Vérification de ${DATA_ROOT}..."
    mkdir -p "$DATA_ROOT"

    # Mot de passe Postgres : fichier séparé (consommé par compose via
    # secrets:/POSTGRES_PASSWORD_FILE), réparé s'il est absent OU vide.
    if [[ ! -s "$PG_PASSWORD_FILE" ]]; then
        echo "  → Génération du mot de passe Postgres..."
        openssl rand -hex 24 > "$PG_PASSWORD_FILE"
        chmod 600 "$PG_PASSWORD_FILE"
        echo "  ✓ ${PG_PASSWORD_FILE} créé"
    fi

    local FIRST_ENV=0
    if [[ ! -f "$ENV_FILE" ]]; then
        echo "  → .env absent — initialisation depuis deploy/.env.example..."
        cp deploy/.env.example "$ENV_FILE"
        chmod 600 "$ENV_FILE"
        FIRST_ENV=1
    fi

    # Complétion des valeurs manquantes ou vides : chaque clé est vérifiée
    # individuellement (un .env partiel doit être réparé, pas ignoré).
    _env_get() { grep -m1 "^${1}=" "$ENV_FILE" 2>/dev/null | cut -d= -f2- | tr -d '\r' || true; }
    _env_set() {
        local key="$1" val="$2"
        if grep -q "^${key}=" "$ENV_FILE" 2>/dev/null; then
            sed -i "s|^${key}=.*|${key}=${val}|" "$ENV_FILE"
        else
            echo "${key}=${val}" >> "$ENV_FILE"
        fi
    }

    if [[ -z "$(_env_get DATABASE_URL)" ]]; then
        # pg_password.txt est la source de vérité : le volume pgdata a été
        # initialisé avec ce mot de passe.
        local PG_PASSWORD
        PG_PASSWORD="$(cat "$PG_PASSWORD_FILE")"
        _env_set DATABASE_URL "postgresql://docflow:${PG_PASSWORD}@postgres:5432/docflow"
        echo "  ✓ DATABASE_URL reconstruite depuis ${PG_PASSWORD_FILE}"
    fi

    if [[ -z "$(_env_get JWT_SECRET)" ]]; then
        _env_set JWT_SECRET "$(openssl rand -hex 32)"
        echo "  ✓ JWT_SECRET généré"
    fi

    if [[ -z "$(_env_get ENCRYPTION_KEY)" ]]; then
        # Clé Fernet : 32 octets base64-urlsafe (openssl rand -base64 ne convient pas).
        _env_set ENCRYPTION_KEY "$(python3 -c \
            "import os, base64; print(base64.urlsafe_b64encode(os.urandom(32)).decode())")"
        echo "  ✓ ENCRYPTION_KEY générée"
    fi

    if [[ -z "$(_env_get RUNTIME_ENV_PATH)" ]]; then
        # Le backend doit savoir où vit CE fichier pour désarmer un flag break-glass
        # (PRUNE_USERS) après usage. Sans lui, la purge est refusée au démarrage.
        _env_set RUNTIME_ENV_PATH "$ENV_FILE"
        echo "  ✓ RUNTIME_ENV_PATH=${ENV_FILE}"
    fi

    if [[ -z "$(_env_get SESSION_COOKIE_SECURE)" ]]; then
        # La stack dev est publiée en CLAIR sur le LAN (pas de proxy TLS devant,
        # cf. le port 8080 du compose). Avec Secure, le navigateur jette le cookie
        # de session et la connexion échoue sans message côté serveur : le symptôme
        # est un écran de login qui boucle, pas une erreur.
        # Le défaut du code est `true` (fail closed) et c'est la bonne valeur ; c'est
        # bien ce script — le seul qui connaisse le mode de publication — qui doit
        # poser l'exception. Ne JAMAIS poser ça dans prod-deploy.sh.
        _env_set SESSION_COOKIE_SECURE "false"
        echo "  ✓ SESSION_COOKIE_SECURE=false (stack dev servie en http)"
    fi

    unset -f _env_get _env_set

    if [[ "$FIRST_ENV" -eq 1 ]]; then
        echo ""
        echo "  ┌─ Premier accès ────────────────────────────────────────────────┐"
        echo "  │  Aucun admin n'est pré-créé. Créer le premier compte via :      │"
        echo "  │  POST /api/setup/init-admin (wizard exposé par l'app au         │"
        echo "  │  premier démarrage, tant qu'aucun utilisateur n'existe).        │"
        echo "  └──────────────────────────────────────────────────────────────────┘"
        echo ""
    else
        echo "  ✓ ${ENV_FILE} existant conservé (clés vides réparées le cas échéant)"
    fi

    # ─── 3) Build + redémarrage ───────────────────────────────────────────────
    echo ""
    echo "==> [3/4] Build de l'image Docker..."
    docker compose -f "$COMPOSE_FILE" build

    echo ""
    echo "==> Redémarrage de la stack..."
    docker compose -f "$COMPOSE_FILE" down --remove-orphans || true
    docker compose -f "$COMPOSE_FILE" up -d --remove-orphans

    echo ""
    docker compose -f "$COMPOSE_FILE" ps

    # ─── 4) Smoke /health ─────────────────────────────────────────────────────
    echo ""
    echo "==> [4/4] Smoke /health (timeout 90s)..."
    smoke_test_health "$COMPOSE_FILE"

    # ─── Déclaration au portail (après le smoke, best-effort) ─────────────────
    declarer_exposition_portail

    # ─── Récapitulatif ────────────────────────────────────────────────────────
    local IP ADMIN_INFO
    IP="$(hostname -I | awk '{print $1}')"
    # docflow n'a pas de mot de passe bootstrap : le premier compte se crée via
    # le wizard init-admin, qui se désactive dès qu'un utilisateur existe.
    if curl -sf -m 3 "http://localhost:8080/api/setup/status" 2>/dev/null \
            | grep -q '"needs_setup": *true'; then
        ADMIN_INFO="aucun compte — créer le premier admin :
            curl -X POST http://${IP}:8080/api/setup/init-admin \\
                 -H 'Content-Type: application/json' \\
                 -d '{\"username\":\"admin\",\"email\":\"admin@example.org\",\"password\":\"...\"}'"
    else
        ADMIN_INFO="compte admin déjà initialisé (wizard désactivé)"
    fi

    echo ""
    echo "═══════════════════════════════════════════════════════════════════"
    echo ""
    echo "  ✓ docflow opérationnel"
    echo ""
    echo "  Accès : http://${IP}:8080"
    echo "  Santé : http://${IP}:8080/health"
    echo "  Admin : ${ADMIN_INFO}"
    echo "  Env   : ${ENV_FILE} (+ ${PG_PASSWORD_FILE})"
    echo ""
    echo "  Logs  : docker compose -f ${COMPOSE_FILE} logs -f app"
    echo ""
    echo "═══════════════════════════════════════════════════════════════════"

    # ─── Entretien hebdomadaire du cache Docker (non bloquant) ────────────────
    # Placé APRÈS le récapitulatif à dessein : le déploiement est déjà confirmé
    # (smoke vert) et n'attend jamais la purge, qui peut durer plusieurs minutes
    # sur un gros cache. Bornée à une fois/semaine par témoin, jamais bloquante.
    echo ""
    echo "==> Entretien Docker (au plus hebdomadaire)..."
    prune_docker_cache "$DATA_ROOT" || true
}

# ─── Déclaration au portail (annuaire des services exposés) ─────────────────
# STANDARD « Exposer un service interne… » : après le smoke, la stack déclare
# ses services au portail via scripts/declarer-exposition.sh, voie AGENT (--me,
# code TOTP). Best-effort et 100 % piloté par l'ENVIRONNEMENT — on ne touche
# jamais /data/.env pour ça :
#   PORTAL_URL       base du portail (ex. https://dev.yoops.org) — vide = no-op
#   PORTAL_TOKEN     code TOTP « <login>:<code> » (jamais journalisé, jamais argv)
#   EXPOSE_WORKSPACE workspace propriétaire côté portail
#   EXPOSE_SERVICE   nom du service (défaut : docflow)
# Le script sous-jacent no-op sans PORTAL_TOKEN/PORTAL_URL et sort à 1 si le portail
# refuse ; ici l'échec est affiché, jamais bloquant : docflow reste déployable hors
# de tout contexte portail. docflow expose UNE
# origine (UI + API + MCP sous /api/mcp), page d'entrée `/` → pas de --path.
declarer_exposition_portail() {
    # Le saut est légitime hors contexte portail, mais il ne doit PAS être muet :
    # un silence ne distingue pas « pas de portail ici » de « portail mal
    # configuré ». C'est ce qui a fait croire docflow déclaré alors qu'il est
    # absent de l'annuaire (bug 0b6b224e). On nomme donc toujours la raison.
    echo ""
    if [[ ! -x scripts/declarer-exposition.sh ]]; then
        echo "==> Déclaration au portail SAUTÉE : scripts/declarer-exposition.sh"
        echo "    absent ou non exécutable (git update-index --chmod=+x si le bit"
        echo "    a été perdu). Le service ne sera PAS dans l'annuaire."
        return 0
    fi

    # Jamais la valeur de PORTAL_TOKEN, seulement son absence.
    local manquants=()
    [[ -n "${PORTAL_URL:-}" ]]       || manquants+=("PORTAL_URL")
    [[ -n "${PORTAL_TOKEN:-}" ]]     || manquants+=("PORTAL_TOKEN")
    [[ -n "${EXPOSE_WORKSPACE:-}" ]] || manquants+=("EXPOSE_WORKSPACE")
    if (( ${#manquants[@]} > 0 )); then
        echo "==> Déclaration au portail SAUTÉE : ${manquants[*]} absent(s) de"
        echo "    l'environnement. Attendu si cette machine est hors contexte"
        echo "    portail ; sinon le service ne sera PAS dans l'annuaire et rien"
        echo "    d'autre ne le signalera."
        return 0
    fi

    local ip
    ip="$(hostname -I | awk '{print $1}')"
    echo "==> Déclaration au portail (workspace ${EXPOSE_WORKSPACE}, service ${EXPOSE_SERVICE:-docflow})..."
    if scripts/declarer-exposition.sh \
        --me \
        --portal "${PORTAL_URL}" \
        --workspace "${EXPOSE_WORKSPACE}" \
        --service "${EXPOSE_SERVICE:-docflow}" \
        --target-host "$ip" \
        --target-port 8080 \
        --scheme http
    then
        echo "    Déclaration acceptée. À contrôler sur l'artefact : le service doit"
        echo "    apparaître dans l'annuaire, pas seulement dans cette sortie."
    else
        # Contexte portail COMPLET et déclaration en échec : anormal. On ne fait pas
        # échouer le déploiement — ce serait un changement de comportement à arbitrer
        # (bug 0b6b224e) — mais ça ne passe plus inaperçu.
        echo "    ÉCHEC de la déclaration alors que le contexte portail est complet."
        echo "    Le déploiement continue, mais le service N'EST PAS déclaré : à"
        echo "    traiter, ce n'est pas un saut légitime."
    fi
}

# ─── Smoke test /health, partagé entre le déploiement normal et --prune ──────
smoke_test_health() {
    local COMPOSE_FILE="$1"
    local SMOKE_OK=0
    local ELAPSED=0
    while [[ $ELAPSED -lt 90 ]]; do
        if curl -sf -m 3 "http://localhost:8080/health" &>/dev/null; then
            SMOKE_OK=1; break
        fi
        sleep 5
        ELAPSED=$(( ELAPSED + 5 ))
    done

    if [[ $SMOKE_OK -ne 1 ]]; then
        echo "" >&2
        echo "  ✗ /health ne répond pas après 90s" >&2
        echo "  Vérifier : docker compose -f ${COMPOSE_FILE} logs --tail=80 app" >&2
        exit 1
    fi
}

# ─── Entretien hebdomadaire du cache Docker ────────────────────────────────────
# Chaque build empile de nouvelles couches ; l'image précédente est détaggée
# mais ses snapshots restent sur disque, et rien ne les récupère. Purge bornée
# AU PLUS une fois par semaine (témoin horodaté), au périmètre volontairement
# restreint :
#   - `docker builder prune -a`  → cache de build (le plus gros gain, sans risque) ;
#   - `docker image prune`       → images dangling (builds précédents détaggés).
# JAMAIS `system prune -a` (supprimerait les images de base, rallongeant tous les
# builds) ni `volume prune` (détruirait les volumes persistants : pgdata Postgres
# et stockage d'artefacts de docflow). La purge ne peut jamais faire échouer le
# déploiement : chaque commande est isolée par `|| true`, la fonction retourne 0.
prune_docker_cache() {
    local DATA_ROOT="$1"
    local WITNESS="${DATA_ROOT}/.last-docker-prune"

    # Témoin frais (< 7 jours) → entretien sauté. `find -mtime +7` n'imprime le
    # fichier que s'il a plus de 7×24 h ; témoin absent → chaîne vide au test
    # `-f` → on purge (et on crée le témoin). Deux déploiements le même jour ne
    # déclenchent donc qu'une purge.
    if [[ -f "$WITNESS" ]] && [[ -z "$(find "$WITNESS" -mtime +7 -print 2>/dev/null)" ]]; then
        echo "  → dernière purge < 7 jours ($(date -r "$WITNESS" '+%Y-%m-%d' 2>/dev/null)), ignorée"
        return 0
    fi

    echo "  → purge du cache de build et des images détaggées..."
    local reclaimed
    reclaimed="$(docker builder prune -a -f 2>/dev/null | tail -1 || true)"
    echo "    builder : ${reclaimed:-—}"
    reclaimed="$(docker image prune -f 2>/dev/null | tail -1 || true)"
    echo "    images  : ${reclaimed:-—}"

    # Témoin posé APRÈS la purge : le prochain déploiement dans les 7 jours
    # sautera l'entretien. Un échec de `touch` ne casse pas le déploiement.
    touch "$WITNESS" 2>/dev/null || true
    echo "  ✓ entretien Docker effectué"
}

# ─── Purge complète de la base ─────────────────────────────────────────────────
# Détruit le volume Postgres puis recrée la stack : base vide comme un premier
# démarrage, migrations réappliquées automatiquement par l'app au boot. Ne
# touche ni au dépôt git ni à l'image déjà buildée. IRRÉVERSIBLE sans backup —
# la confirmation littérale est vérifiée par l'appelant (main), pas ici.
prune_database() {
    local COMPOSE_FILE="$1"

    echo "==> [1/2] Purge du volume Postgres (down -v)..."
    docker compose -f "$COMPOSE_FILE" down -v --remove-orphans

    echo ""
    echo "==> Redémarrage de la stack (base vide)..."
    docker compose -f "$COMPOSE_FILE" up -d --remove-orphans

    echo ""
    docker compose -f "$COMPOSE_FILE" ps

    echo ""
    echo "==> [2/2] Smoke /health (timeout 90s)..."
    smoke_test_health "$COMPOSE_FILE"

    echo ""
    echo "═══════════════════════════════════════════════════════════════════"
    echo ""
    echo "  ✓ Base purgée — instance repartie à vide"
    echo ""
    echo "  Créer le premier compte admin :"
    echo "    curl -X POST http://localhost:8080/api/setup/init-admin \\"
    echo "         -H 'Content-Type: application/json' \\"
    echo "         -d '{\"username\":\"admin\",\"email\":\"...\",\"password\":\"...\"}'"
    echo ""
    echo "═══════════════════════════════════════════════════════════════════"
}

# ─── Reset du mot de passe d'un compte admin ──────────────────────────────────
# Stack déjà démarrée requise ; ne touche ni au dépôt git ni à l'image.
# Email et mot de passe sont fournis par l'appelant : cette fonction n'en
# génère ni n'en affiche jamais — rien de sensible n'apparaît dans la sortie
# du script ni dans ses logs.
reset_admin_password() {
    local COMPOSE_FILE="$1"
    local TARGET_EMAIL="$2"
    local NEW_PASSWORD="$3"

    echo "==> Reset du mot de passe admin (${TARGET_EMAIL})..."

    local RUNNING
    RUNNING="$(docker compose -f "$COMPOSE_FILE" ps --services --status running)"
    if ! grep -qx "app" <<<"$RUNNING" || ! grep -qx "postgres" <<<"$RUNNING"; then
        echo "ERREUR : la stack n'est pas démarrée (app + postgres) — lancer un déploiement d'abord." >&2
        exit 1
    fi

    # La substitution de variable :'nom' de psql n'est appliquée qu'en mode
    # script (stdin/-f) — PAS avec -c, qui envoie la commande telle quelle
    # (vérifié empiriquement, contre-intuitif). D'où le `printf | psql`
    # plutôt que `psql -c` pour toute requête paramétrée ci-dessous.
    local EXISTS
    EXISTS="$(printf '%s\n' "SELECT 1 FROM app_user WHERE email = :'email' AND is_admin = true;" \
        | docker compose -f "$COMPOSE_FILE" exec -T postgres \
            psql -U docflow -d docflow -v email="$TARGET_EMAIL" -tA)"
    if [[ -z "$EXISTS" ]]; then
        echo "ERREUR : aucun compte admin avec l'email '${TARGET_EMAIL}'." >&2
        exit 1
    fi

    local NEW_HASH
    # Hash calculé DANS le container app : garantit la même version
    # d'argon2-cffi que celle utilisée par l'application elle-même. Le mot
    # de passe transite par stdin, jamais en argv (évite qu'il apparaisse
    # dans une liste de process).
    NEW_HASH="$(printf '%s' "$NEW_PASSWORD" | docker compose -f "$COMPOSE_FILE" exec -T app \
        python3 -c "import sys; from argon2 import PasswordHasher; print(PasswordHasher().hash(sys.stdin.read()))")"

    printf '%s\n' "UPDATE app_user SET password_hash = :'hash' WHERE email = :'email';" \
        | docker compose -f "$COMPOSE_FILE" exec -T postgres \
            psql -U docflow -d docflow -v email="$TARGET_EMAIL" -v hash="$NEW_HASH" \
        || { echo "ERREUR : la mise à jour en base a échoué." >&2; exit 1; }

    echo "✓ Mot de passe mis à jour pour ${TARGET_EMAIL}."
}

main "$@"
