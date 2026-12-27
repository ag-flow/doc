from __future__ import annotations

import asyncio
import json
import uuid
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit

import asyncpg
import httpx
import structlog

from docflow.automations import events_query, precheck
from docflow.automations.obo_sign import bearer_secret, obo_headers
from docflow.automations.substitution import render_and_validate, unresolved_variables
from docflow.config.base_url import effective_base_url
from docflow.instance_settings import public_address
from docflow.net.ssrf import SSRFError, validate_public_url
from docflow.observability import correlation as corr

log = structlog.get_logger(__name__)

_HTTP_TIMEOUT = 15.0
# Rétention du journal d'events consommé par les automates (heures).
_EVENT_RETENTION_HOURS = 168  # 7 jours
# Longueur max de l'extrait du corps de réponse remonté (test « jouer l'event »).
_BODY_EXCERPT = 500
# Nombre de runs conservés en base par automate (historique).
_RUN_HISTORY_KEEP = 20
# Tentatives d'émission avant dead-letter (reprise persistante des échecs). Aligné
# sur le producteur workflow (events/worker MAX_ATTEMPTS=8).
_MAX_ATTEMPTS = 8


def _is_internal_target(url: str, settings: object) -> bool:
    """Vrai si l'hôte de `url` est reconnu INTERNE (suffixe allowlisté).

    Décide la propagation du contexte de trace (STANDARD §3) : seule une cible
    interne reçoit `traceparent`/baggage. FAIL-CLOSED : allowlist vide → False,
    on ne propage vers rien tant qu'un hôte interne n'est pas explicitement déclaré.
    """
    suffixes = getattr(settings, "trace_propagation_internal_hosts", None) or []
    host = (urlsplit(url).hostname or "").lower()
    if not host:
        return False
    return any(host == s.lower() or host.endswith("." + s.lower().lstrip(".")) for s in suffixes)


@dataclass
class ExecResult:
    """Résultat d'un appel d'automate : statut + détails (aperçu + historique).

    `status` = 'ok'/'failed' (2xx = ok). `http_status`/`body` renseignés quand
    l'appel HTTP a bien eu lieu ; `body` = corps/message de RÉPONSE (ou raison
    de l'échec amont : secret, corps, URL). `request_body` = corps ENVOYÉ, avec
    les variables déjà résolues."""

    status: str
    http_status: int | None = None
    body: str | None = None
    request_body: str | None = None


# ── Résolution de secret ──────────────────────────────────────────────────────


async def resolve_secret(secret_ref: str, *, pool: asyncpg.Pool, settings: object) -> str:
    """Résout ${vault://wallet:/path} via Harpocrate. Point d'injection unique."""
    from docflow.secrets.resolver import resolve
    from docflow.secrets.secret import Secret

    harpo_url: str | None = getattr(settings, "harpocrate_url", None)
    enc_key_obj = getattr(settings, "encryption_key", None)
    enc_key: str | None = enc_key_obj.reveal() if enc_key_obj is not None else None
    return await resolve(
        Secret(secret_ref),
        harpocrate_url=harpo_url,
        pool=pool,
        enc_key=enc_key,
    )


# ── Variables exposées au template ────────────────────────────────────────────


class _Snapshot:
    __slots__ = ("title", "content", "ws_slug", "block_slug", "doc_type", "functional_type_slug")

    def __init__(
        self,
        title: str | None,
        content: str | None,
        ws_slug: str | None,
        block_slug: str | None,
        doc_type: str | None,
        functional_type_slug: str | None,
    ) -> None:
        self.title = title
        self.content = content
        self.ws_slug = ws_slug
        self.block_slug = block_slug
        self.doc_type = doc_type
        self.functional_type_slug = functional_type_slug


async def _doc_snapshot(conn: asyncpg.Connection, doc_id: uuid.UUID) -> _Snapshot | None:
    """Snapshot courant du document (None s'il n'existe plus).

    Contenu = document_version à la version courante ; ws_slug/block_slug servent
    à construire l'URL de consultation ; doc_type = type technique (md | csv) ;
    functional_type_slug = type fonctionnel (epic, feature…), exposé aux gabarits
    d'indexation qui le référencent même sur des events qui ne le portent pas.
    """
    row = await conn.fetchrow(
        """
        SELECT d.title, d.type AS doc_type, dv.content,
               w.slug AS ws_slug, b.slug AS block_slug,
               ft.slug AS functional_type_slug
        FROM document d
        JOIN workspace w ON w.workspace_technical_key = d.workspace_technical_key
        LEFT JOIN data_block b ON b.id = d.data_block_ref
        LEFT JOIN functional_type ft ON ft.id = d.functional_type_ref
        LEFT JOIN document_version dv
            ON dv.document_ref = d.doc_technical_key AND dv.version_number = d.version
        WHERE d.doc_technical_key = $1
        """,
        doc_id,
    )
    if row is None:
        return None
    return _Snapshot(
        row["title"],
        row["content"],
        row["ws_slug"],
        row["block_slug"],
        row["doc_type"],
        row["functional_type_slug"],
    )


def _doc_url(
    base_url: str | None,
    doc_id: uuid.UUID | None,
    ws_slug: str | None,
    block_slug: str | None,
) -> str:
    """URL de consultation du document dans docflow.

    Absolue, ou VIDE : sans adresse publique connue (`effective_base_url`) comme
    quand les éléments manquent (ex. document supprimé). Jamais un chemin relatif :
    ragflow n'accepte que `http(s)://` et refuserait le document ENTIER (422), alors
    qu'un lien vide laisse l'indexation continuer et garde le lien déjà connu."""
    if not (base_url and doc_id and ws_slug and block_slug):
        return ""
    return f"{base_url.rstrip('/')}/ws/{ws_slug}/blocs/{block_slug}/documents/{doc_id}"


def _parse_business(raw: Any) -> dict[str, Any]:
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, str):
        try:
            parsed = json.loads(raw)
            return parsed if isinstance(parsed, dict) else {}
        except json.JSONDecodeError:
            return {}
    return {}


def _variables(
    event_code: str,
    business: dict[str, Any],
    doc_id: uuid.UUID | None,
    snap: _Snapshot | None,
    base_url: str | None,
) -> dict[str, str]:
    """Variables du body_template : contenu doc + URL + propriétés de l'event.

    - `{id_document}`, `{title}`, `{content}` : snapshot courant du document.
    - `{doc_type}` : type technique du document (`md` ou `csv`).
    - `{doc_url}` : URL de consultation du document dans docflow.
    - `{event.code}` : l'eventCode déclencheur.
    - `{event.<prop>}` : chaque propriété métier de l'event (documentId,
      workspaceSlug, blockSlug, parentId, version, functionalTypeSlug…).
    """
    doc_ref = str(doc_id) if doc_id else str(business.get("documentId", ""))
    variables: dict[str, str] = {
        "id_document": doc_ref,
        "title": snap.title or "" if snap else "",
        "content": snap.content or "" if snap else "",
        "doc_type": snap.doc_type or "" if snap else "",
        "doc_url": _doc_url(
            base_url,
            doc_id,
            snap.ws_slug if snap else None,
            snap.block_slug if snap else None,
        ),
        "event.code": event_code,
    }
    for key, value in business.items():
        variables[f"event.{key}"] = "" if value is None else str(value)
    # blockSlug / functionalTypeSlug ne figurent pas dans le business de tous les
    # eventCodes (updated.v1, refreshed.v1… ne les portent pas). On les résout
    # depuis le snapshot courant pour que les gabarits d'indexation les obtiennent
    # quel que soit l'event ; le business reste prioritaire quand il les porte
    # (created.v1, deleted.v1 — ce dernier n'a plus de snapshot).
    if snap is not None:
        variables.setdefault("event.blockSlug", snap.block_slug or "")
        variables.setdefault("event.functionalTypeSlug", snap.functional_type_slug or "")
    return variables


# ── Curseur ───────────────────────────────────────────────────────────────────


async def _prune_runs(conn: asyncpg.Connection, automation_id: uuid.UUID) -> None:
    """Ne conserve que les N runs RÉSOLUS les plus récents de l'automate.

    Un run échoué encore actif (status='failed' et non dead-letter) porte l'état
    de reprise (attempts) : le purger le ferait réémettre depuis zéro à l'infini
    (attempts jamais atteint) — il n'est donc JAMAIS élagué tant qu'il n'est pas
    résolu (ok ou dead-letter)."""
    await conn.execute(
        """
        DELETE FROM automation_run
        WHERE automation_ref = $1
          AND NOT (status = 'failed' AND dead_letter = false)
          AND id NOT IN (
            SELECT id FROM automation_run
            WHERE automation_ref = $1 AND NOT (status = 'failed' AND dead_letter = false)
            ORDER BY executed_at DESC, id DESC LIMIT $2
          )
        """,
        automation_id,
        _RUN_HISTORY_KEEP,
    )


async def _advance(conn: asyncpg.Connection, automation_id: uuid.UUID, seq: int) -> None:
    await conn.execute(
        """
        INSERT INTO automation_cursor (automation_ref, last_seq, updated_at)
        VALUES ($1, $2, now())
        ON CONFLICT (automation_ref)
        DO UPDATE SET last_seq = EXCLUDED.last_seq, updated_at = now()
        """,
        automation_id,
        seq,
    )


# ── Exécution d'un appel HTTP ─────────────────────────────────────────────────


@dataclass
class _Prepared:
    """Ce que l'appel HTTP a besoin de lire en base, lu AVANT de l'émettre.

    Sépare les lectures (qui exigent une connexion) de l'I/O réseau (qui n'en
    exige aucune) : une connexion du pool ne doit jamais rester immobilisée
    pendant un appel HTTP, sous peine d'épuiser le pool.
    """

    variables: dict[str, str]
    header_rows: list[asyncpg.Record]


async def _prepare(
    conn: asyncpg.Connection,
    automation: asyncpg.Record,
    event: dict[str, Any],
    settings: object,
) -> _Prepared:
    """Lectures préalables à l'appel : snapshot du document et en-têtes bruts."""
    business = _parse_business(event["business"])
    doc_id: uuid.UUID | None = event["document_ref"]
    snap = await _doc_snapshot(conn, doc_id) if doc_id is not None else None
    base_url = effective_base_url(settings)
    variables = _variables(event["event_code"], business, doc_id, snap, base_url)
    header_rows = await conn.fetch(
        "SELECT name, value, secret_ref, value_prefix, enabled "
        "FROM automation_header WHERE automation_ref = $1",
        automation["id"],
    )
    return _Prepared(variables, list(header_rows))


async def _dispatch(
    automation: asyncpg.Record,
    event: dict[str, Any],
    prep: _Prepared,
    pool: asyncpg.Pool,
    settings: object,
) -> ExecResult:
    """Émet l'appel HTTP à partir des lectures de `_prepare`.

    Ne prend AUCUNE connexion du pool en propre : le `pool` n'est passé que pour
    la résolution de secret, qui acquiert et relâche la sienne.
    """
    doc_id: uuid.UUID | None = event["document_ref"]
    variables = prep.variables

    headers: dict[str, str] = {}
    for h in prep.header_rows:
        if not h["enabled"]:
            continue
        prefix = h["value_prefix"] or ""
        if h["secret_ref"]:
            try:
                resolved = await resolve_secret(h["secret_ref"], pool=pool, settings=settings)
            except Exception as exc:
                log.error(
                    "automation_secret_resolution_failed",
                    automation_id=str(automation["id"]),
                    header=h["name"],
                    error=str(exc),
                    exc_info=True,
                )
                return ExecResult("failed", body=f"résolution du secret « {h['name']} » échouée")
            headers[h["name"]] = prefix + resolved
        elif h["value"] is not None:
            headers[h["name"]] = prefix + h["value"]

    # Relais OBO sortant (`force_obo`) : posé ICI, avant tout calcul de corps
    # ou de cible, pour qu'un corps/URL invalide plus loin ne masque jamais un
    # appel qui aurait dû être refusé. Fail-closed : `force_obo=True` promet
    # explicitement de parler au nom de l'acteur de l'event — sans acteur
    # journalisé (`ctx.actor_guid`) ET sans secret porteur (le header
    # `Authorization: Bearer` déjà résolu ci-dessus), on NE PART PAS au nom de
    # personne. `ctx` est calculé ici et réutilisé plus bas pour la
    # propagation de trace (même contexte de corrélation, un seul calcul).
    #
    # `"force_obo" in automation.keys()` : les appelants manuels historiques
    # (`service.replay_run`/`run_next_pending`/`advance_pending`) sélectionnent
    # l'automate sans cette colonne — absence traitée comme False, même garde
    # que `_precheck_spec` plus bas pour `precheck`. Régression nulle.
    ctx = corr.from_event_row(event)
    force_obo = bool(automation["force_obo"]) if "force_obo" in automation.keys() else False
    if force_obo:
        secret = bearer_secret(headers)
        if ctx is not None and ctx.actor_guid and secret:
            # Jamais logué : `secret` est la clé HMAC, la signature l'engage.
            headers.update(obo_headers(ctx.actor_guid, secret))
        else:
            log.warning("obo.actor_missing", automation_id=str(automation["id"]))
            return ExecResult("defer")

    body: str | None = None
    if automation["body_template"]:
        # Fail-loud : une variable non résolue ne part JAMAIS en silence (elle
        # partirait sinon en clair, ex. « {event.blockSlug} », dans un JSON encore
        # valide → corpus RAG pollué sans alerte). Le run échoue, les variables
        # manquantes sont nommées dans le journal, aucun POST n'est émis.
        missing = unresolved_variables(automation["body_template"], variables)
        if missing:
            log.warning(
                "automation_body_unresolved_variables",
                automation_id=str(automation["id"]),
                event_code=event["event_code"],
                variables=missing,
            )
            return ExecResult(
                "failed",
                body="variables non résolues dans le gabarit : " + ", ".join(missing),
                request_body=automation["body_template"],
            )
        body = render_and_validate(automation["body_template"], variables)
        if body is None:
            log.warning(
                "automation_body_render_failed",
                automation_id=str(automation["id"]),
                event_code=event["event_code"],
            )
            return ExecResult("failed", body="corps JSON invalide après substitution")
        headers.setdefault("Content-Type", "application/json")

    try:
        await validate_public_url(automation["url"])
    except SSRFError as exc:
        log.warning(
            "automation_url_rejected",
            automation_id=str(automation["id"]),
            error=str(exc),
            exc_info=True,
        )
        return ExecResult("failed", body=f"URL refusée : {exc}", request_body=body)

    # Frontière de propagation (STANDARD §3/§4) : vers une cible INTERNE
    # allowlistée on relaie traceparent + baggage pour que le fil tienne de bout
    # en bout (cas type : indexation ragflow sur document.created/updated/deleted).
    # Vers une cible EXTERNE (hors allowlist), on ne pose RIEN : la topologie
    # interne ne franchit pas la frontière de confiance. Asymétrie voulue.
    # `ctx` déjà calculé plus haut (relais OBO) : même contexte, pas recalculé.
    if ctx is not None and _is_internal_target(automation["url"], settings):
        corr.inject_internal(headers, ctx)

    try:
        async with httpx.AsyncClient(timeout=_HTTP_TIMEOUT) as client:
            resp = await client.request(
                automation["http_method"],
                automation["url"],
                headers=headers,
                content=body.encode() if body is not None else None,
            )
        status = "ok" if resp.is_success else "failed"
        log.info(
            "automation_executed",
            automation_id=str(automation["id"]),
            event_code=event["event_code"],
            doc_id=str(doc_id) if doc_id else None,
            http_status=resp.status_code,
            status=status,
        )
        return ExecResult(status, resp.status_code, resp.text[:_BODY_EXCERPT], request_body=body)
    except Exception as exc:
        log.warning(
            "automation_http_failed",
            automation_id=str(automation["id"]),
            event_code=event["event_code"],
            error=str(exc),
            exc_info=True,
        )
        return ExecResult("failed", body=str(exc), request_body=body)


async def execute(
    conn: asyncpg.Connection,
    automation: asyncpg.Record,
    event: dict[str, Any],
    pool: asyncpg.Pool,
    settings: object,
) -> ExecResult:
    """Exécute l'appel HTTP de l'automate pour un event donné.

    `event` = {event_code, document_ref (uuid|None), business (dict|json str)}.
    Tient `conn` pendant tout l'appel : réservé aux appelants unitaires (run
    manuel). Le worker, lui, enchaîne `_prepare` / `_dispatch` pour relâcher la
    connexion pendant l'I/O réseau.
    """
    prep = await _prepare(conn, automation, event, settings)
    return await _dispatch(automation, event, prep, pool, settings)


# ── Tick par automate ─────────────────────────────────────────────────────────


async def _read_batch(
    conn: asyncpg.Connection, automation: asyncpg.Record, codes: list[str]
) -> list[asyncpg.Record]:
    """Curseur + workspaces couverts → lot d'events à traiter (vide si aucun)."""
    cursor: int = (
        await conn.fetchval(
            "SELECT last_seq FROM automation_cursor WHERE automation_ref = $1",
            automation["id"],
        )
        or 0
    )
    # Portée multi-workspaces : les events de TOUS les workspaces couverts.
    #
    # Une liste VIDE n'est pas un court-circuit : c'est « aucun filtre de portée »,
    # donc l'instance entière — même règle que les codes d'event, les blocs et les
    # types, et c'est ce que l'écran annonce (« aucun coché = tous les workspaces »).
    # `events_query` l'applique déjà par `cardinality($1) = 0 OR …` ; un `return []`
    # ici rétablissait l'ancienne sémantique « aucun workspace = ne se déclenche
    # jamais » pour le seul worker. Le compteur, lui, appliquait la bonne règle :
    # l'automate affichait une file qui montait sans que rien ne soit traité, sans
    # erreur ni report — donc sans un seul log pour le dire.
    wks: list[uuid.UUID] = [
        r["workspace_technical_key"]
        for r in await conn.fetch(
            "SELECT workspace_technical_key FROM automation_workspace WHERE automation_ref = $1",
            automation["id"],
        )
    ]
    return await events_query.matching_batch(
        conn,
        wks,
        codes,
        list(automation["block_slugs"] or []),
        list(automation["functional_type_slugs"] or []),
        automation["id"],
        cursor,
        100,
        list(automation["block_templates"] or []),
    )


async def _is_hot(
    conn: asyncpg.Connection, automation: asyncpg.Record, doc_ref: uuid.UUID | None
) -> bool:
    """Le document est-il dans sa fenêtre de debounce (modification récente) ?"""
    if automation["delay_minutes"] <= 0 or doc_ref is None:
        return False
    hot = await events_query.hot_documents(conn, [doc_ref], automation["delay_minutes"])
    return bool(hot)


async def _record_run(
    conn: asyncpg.Connection, automation: asyncpg.Record, row: asyncpg.Record, res: ExecResult
) -> None:
    """Historise l'issue de l'appel pour cet event (dédup sur event_seq)."""
    doc_ref: uuid.UUID | None = row["document_ref"]
    version: int | None = None
    if doc_ref is not None:
        version = await conn.fetchval(
            "SELECT version FROM document WHERE doc_technical_key = $1", doc_ref
        )
    await conn.execute(
        """
        INSERT INTO automation_run
            (automation_ref, document_ref, document_version, change_log_seq,
             event_seq, status, http_status, url, request_body, response_body, event_code)
        VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11)
        ON CONFLICT (automation_ref, event_seq) WHERE event_seq IS NOT NULL DO NOTHING
        """,
        automation["id"],
        doc_ref,
        version,
        row["seq"],
        row["seq"],
        res.status,
        res.http_status,
        automation["url"],
        res.request_body,
        res.body,
        row["event_code"],
    )


def _precheck_spec(automation: asyncpg.Record) -> dict[str, Any] | None:
    """Spécification de pré-condition, ou None si l'automate n'en a pas.

    Tolère les deux formes rendues par asyncpg selon le pilote (`jsonb` décodé
    ou texte) : une différence de décodage ne doit pas faire disparaître une
    pré-condition en silence — elle enverrait l'appel qu'elle devait retenir.
    """
    raw = automation["precheck"] if "precheck" in automation.keys() else None
    if not raw:
        return None
    if isinstance(raw, str):
        try:
            parsed = json.loads(raw)
        except ValueError:
            return None
        return parsed if isinstance(parsed, dict) else None
    return raw if isinstance(raw, dict) else None


async def _run_precheck(
    automation: asyncpg.Record,
    spec: dict[str, Any],
    variables: dict[str, str],
    event: dict[str, Any],
) -> tuple[precheck.Outcome | None, ExecResult | None]:
    """Interroge la cible et rend l'issue, ou un échec à historiser.

    Un échec de la pré-condition elle-même (url invalide, variable non résolue,
    cible injoignable) n'est PAS un « ne pas appeler » : c'est un run `failed`,
    donc compté, réessayé et abandonné comme les autres. Le confondre avec un
    `skip` ferait disparaître une panne dans un silence qui ressemble à du
    travail normal.
    """
    try:
        url, method = precheck.render_target(spec, variables)
        await validate_public_url(url)
    except (ValueError, SSRFError) as exc:
        return None, ExecResult("failed", body=f"pré-condition : {exc}")

    try:
        async with httpx.AsyncClient(timeout=_HTTP_TIMEOUT) as client:
            resp = await client.request(method, url)
        outcome = precheck.evaluate(spec, status=resp.status_code, body=resp.text)
    except ValueError as exc:  # spécification invalide (default/then)
        return None, ExecResult("failed", body=f"pré-condition : {exc}")
    except Exception as exc:
        log.warning(
            "automation_precheck_failed",
            automation_id=str(automation["id"]),
            error=str(exc),
            exc_info=True,
        )
        return None, ExecResult("failed", body=f"pré-condition injoignable : {exc}")

    # Un automate qui s'abstient DOIT le dire : sans cette ligne, « rien à
    # faire » et « en panne » produisent exactement les mêmes journaux.
    log.info(
        "automation_precheck",
        automation_id=str(automation["id"]),
        event_code=event["event_code"],
        http_status=resp.status_code,
        outcome=outcome,
    )
    return outcome, None


async def _process_event(
    pool: asyncpg.Pool,
    automation: asyncpg.Record,
    row: asyncpg.Record,
    settings: object,
    *,
    deferred: bool,
) -> bool:
    """Traite un event du lot ; retourne le drapeau `deferred` mis à jour.

    Une connexion est acquise pour les lectures, RELÂCHÉE pendant l'appel HTTP,
    puis ré-acquise pour écrire le résultat : le pool n'est jamais immobilisé
    par un endpoint lent.
    """
    event_seq: int = row["seq"]
    async with pool.acquire() as conn:
        already_done = await conn.fetchval(
            "SELECT 1 FROM automation_run WHERE automation_ref = $1 AND event_seq = $2",
            automation["id"],
            event_seq,
        )
        if already_done:
            if not deferred:
                await _advance(conn, automation["id"], event_seq)
            return deferred
        if await _is_hot(conn, automation, row["document_ref"]):
            return True
        event = {
            "event_code": row["event_code"],
            "document_ref": row["document_ref"],
            "business": row["business"],
            # Contexte de corrélation journalisé avec l'event : le worker le
            # relaie vers la cible interne (A4), sans le réécrire.
            "correlation_id": row["correlation_id"],
            "correlation_kind": row["correlation_kind"],
            "origin": row["origin"],
            "traceparent": row["traceparent"],
            # Acteur à l'origine de l'event : alimente le relais OBO sortant
            # (`force_obo`) via `from_event_row`. Sans ce report, `actor_guid`
            # resterait None et un `force_obo=True` différerait à l'infini.
            "actor_guid": row["actor_guid"],
        }
        prep = await _prepare(conn, automation, event, settings)

    spec = _precheck_spec(automation)
    if spec is not None:
        outcome, failure = await _run_precheck(automation, spec, prep.variables, event)
        if outcome == "defer":
            # Gèle le curseur comme un document chaud : l'event revient au
            # prochain tick, sans run et sans compter de tentative. C'est ce qui
            # évite le dead-letter d'un document dont le corpus n'existe pas
            # ENCORE — différer n'est pas échouer.
            return True
        if outcome == "skip" or failure is not None:
            res = failure if failure is not None else ExecResult("skipped")
            async with pool.acquire() as conn, conn.transaction():
                await _record_run(conn, automation, row, res)
                await _prune_runs(conn, automation["id"])
                if not deferred:
                    await _advance(conn, automation["id"], event_seq)
            return deferred

    res = await _dispatch(automation, event, prep, pool, settings)

    if res.status == "defer":
        # OBO (`force_obo`) sans acteur ni secret porteur : même traitement que
        # le `defer` de la pré-condition ci-dessus — aucun run, curseur GELÉ,
        # l'event revient au prochain tick. Ni un échec (pas de tentative
        # comptée, pas de dead-letter), ni un appel émis au nom de personne.
        return True

    async with pool.acquire() as conn:
        # Chaîne de responsabilité : match + appel RÉUSSI d'un automate
        # stop_chain → l'event est consommé, les priorités inférieures
        # ne le traiteront pas.
        if automation["stop_chain"] and res.status == "ok":
            await events_query.consume(conn, event_seq, automation["id"])
        await _record_run(conn, automation, row, res)
        await _prune_runs(conn, automation["id"])
        if not deferred:
            await _advance(conn, automation["id"], event_seq)
    return deferred


async def _log_deferred(
    pool: asyncpg.Pool, automation: asyncpg.Record, rows: list[asyncpg.Record]
) -> None:
    """Un tick qui diffère doit le DIRE.

    Sans cette ligne, un automate qui attend et un automate en panne produisent
    exactement les mêmes logs : rien. C'est ce silence qui a fait diagnostiquer
    un blocage sur 78 events simplement mis en attente par le debounce.

    UNE ligne par tick, pas une par event : 78 lignes toutes les 60 secondes
    noieraient le signal qu'on cherche à donner.

    `resume_at` est le PREMIER instant où quelque chose repart — le curseur étant
    gelé sur le premier document chaud, c'est lui qui débloque la file.
    """
    delay: int = automation["delay_minutes"] or 0
    doc_refs = {r["document_ref"] for r in rows if r["document_ref"] is not None}
    if delay <= 0 or not doc_refs:
        return

    async with pool.acquire() as conn:
        hot = await events_query.hot_documents(conn, list(doc_refs), delay)

    if not hot:
        return
    log.info(
        "automation_tick_deferred",
        automation_id=str(automation["id"]),
        deferred_documents=len(hot),
        delay_minutes=delay,
        resume_at=min(hot.values()).isoformat(),
    )


def _warn_empty_doc_url(automation: asyncpg.Record, settings: object) -> None:
    """Sans adresse publique connue, `{doc_url}` part vide : le DIRE.

    Jamais une adresse locale à la place (elle partirait au dehors en silence,
    l'appel répondant 202). Une ligne par tick, pas une par event.
    """
    if "{doc_url}" not in (automation["body_template"] or ""):
        return
    if effective_base_url(settings) is None:
        log.warning(
            "automation_doc_url_empty",
            automation_id=str(automation["id"]),
            hint="lien vide : régler l'adresse publique (page Administration ou PUBLIC_BASE_URL)",
        )


async def run_tick(pool: asyncpg.Pool, automation: asyncpg.Record, settings: object) -> None:
    # Un filtre vide ne filtre pas : sans code coché, l'automate se déclenche sur
    # TOUS les events. C'est la règle uniforme des sections de filtre, et elle est
    # signalée en rouge dans l'écran d'édition.
    codes: list[str] = list(automation["event_codes"] or [])

    async with pool.acquire() as conn:
        rows = await _read_batch(conn, automation, codes)
    if rows:
        _warn_empty_doc_url(automation, settings)

    # Le curseur = plus petit seq non traité. On l'avance tant qu'aucun
    # document « chaud » (dans sa fenêtre de debounce) n'est rencontré ;
    # dès qu'on diffère un document chaud, on gèle le curseur (deferred)
    # sans bloquer le reste du batch. La table automation_run (event_seq)
    # protège contre le double traitement des events au-delà du gel.
    deferred = False
    for row in rows:
        deferred = await _process_event(pool, automation, row, settings, deferred=deferred)

    # Rien à dire quand rien n'est différé : pas de bruit périodique.
    if deferred:
        await _log_deferred(pool, automation, list(rows))

    # Reprise persistante : les émissions échouées (curseur déjà passé) sont
    # rejouées ici, indépendamment du curseur — donc SANS bloquer le flux des
    # nouveaux events. Une écriture non indexée est ainsi rattrapable.
    await _retry_failed(pool, automation, settings)


async def _retry_failed(pool: asyncpg.Pool, automation: asyncpg.Record, settings: object) -> None:
    """Réémet les runs `failed` non dead-letter dont l'event est encore au journal.

    Succès → status 'ok' (rattrapé). Échec persistant au-delà de _MAX_ATTEMPTS, ou
    event purgé du journal → dead-letter + journal `automation_event_dead_letter`
    (le signal qu'un flux d'indexation ne parvient plus — à alerter côté supervision,
    au lieu d'une perte silencieuse)."""
    async with pool.acquire() as conn:
        failed = await conn.fetch(
            "SELECT event_seq, attempts FROM automation_run "
            "WHERE automation_ref = $1 AND status = 'failed' AND dead_letter = false "
            "AND event_seq IS NOT NULL ORDER BY event_seq LIMIT 100",
            automation["id"],
        )
    for r in failed:
        seq = r["event_seq"]
        attempts = int(r["attempts"]) + 1
        async with pool.acquire() as conn:
            ev = await conn.fetchrow(
                "SELECT de.seq, de.document_ref, de.event_code, de.business, "
                "de.correlation_id, de.correlation_kind, de.origin, de.traceparent, de.actor_guid "
                "FROM document_event de WHERE de.seq = $1",
                seq,
            )
            if ev is None:
                # Event purgé (au-delà de la rétention) : plus rejouable.
                await conn.execute(
                    "UPDATE automation_run SET dead_letter = true "
                    "WHERE automation_ref = $1 AND event_seq = $2",
                    automation["id"],
                    seq,
                )
                log.warning(
                    "automation_event_dead_letter",
                    automation_id=str(automation["id"]),
                    event_seq=seq,
                    reason="event_purged",
                )
                continue
            event = {
                "event_code": ev["event_code"],
                "document_ref": ev["document_ref"],
                "business": ev["business"],
                # Contexte de corrélation journalisé avec l'event : le worker le
                # relaie vers la cible interne (A4), sans le réécrire.
                "correlation_id": ev["correlation_id"],
                "correlation_kind": ev["correlation_kind"],
                "origin": ev["origin"],
                "traceparent": ev["traceparent"],
                # Acteur à l'origine de l'event : alimente le relais OBO sortant
                # (`force_obo`) via `from_event_row`. Sans ce report, `actor_guid`
                # resterait None et un `force_obo=True` différerait à l'infini —
                # et `_retry_failed` ne reprend que `status='failed'`, donc un run
                # passé en `defer` n'y est plus jamais repris (abandon silencieux).
                "actor_guid": ev["actor_guid"],
            }
            prep = await _prepare(conn, automation, event, settings)

        res = await _dispatch(automation, event, prep, pool, settings)

        dead = res.status != "ok" and attempts >= _MAX_ATTEMPTS
        async with pool.acquire() as conn:
            await conn.execute(
                "UPDATE automation_run SET status = $3, attempts = $4, dead_letter = $5, "
                "http_status = $6, response_body = $7, executed_at = now() "
                "WHERE automation_ref = $1 AND event_seq = $2",
                automation["id"],
                seq,
                res.status,
                attempts,
                dead,
                res.http_status,
                res.body,
            )
        if res.status == "ok":
            log.info(
                "automation_event_recovered",
                automation_id=str(automation["id"]),
                event_seq=seq,
                attempts=attempts,
            )
        elif dead:
            log.warning(
                "automation_event_dead_letter",
                automation_id=str(automation["id"]),
                event_seq=seq,
                attempts=attempts,
                http_status=res.http_status,
                reason="max_attempts",
            )


# ── Purge du journal d'events ─────────────────────────────────────────────────


async def _purge_events(pool: asyncpg.Pool) -> None:
    """Purge les events plus vieux que la rétention ET déjà dépassés par TOUS
    les curseurs d'automation (aucun automate ne les retraitera)."""
    async with pool.acquire() as conn:
        await conn.execute(
            """
            DELETE FROM document_event
            WHERE occurred_at < now() - ($1 || ' hours')::interval
              AND seq <= COALESCE((SELECT min(last_seq) FROM automation_cursor), seq)
            """,
            str(_EVENT_RETENTION_HOURS),
        )


# ── Boucle principale ─────────────────────────────────────────────────────────


async def tick(pool: asyncpg.Pool, settings: object) -> None:
    # L'adresse des liens `{doc_url}` peut avoir changé hors de ce processus
    # (restauration d'une sauvegarde) : relue à chaque tick.
    await public_address.reload(pool)
    async with pool.acquire() as conn:
        # Ordre d'évaluation : la priorité par workspace (position de la table
        # de liaison). Un automate multi-workspaces est évalué UNE fois par
        # tick (curseur unique) — sa priorité effective est la plus haute
        # (min des positions) parmi ses workspaces.
        automations = await conn.fetch(
            "SELECT id, workspace_technical_key, event_codes, block_slugs, block_templates, "
            "stop_chain, "
            "functional_type_slugs, delay_minutes, url, http_method, body_template, precheck, "
            "force_obo, "
            "(SELECT COALESCE(min(position), 2147483647) FROM automation_workspace aw "
            " WHERE aw.automation_ref = automation.id) AS prio "
            "FROM automation WHERE active = true "
            "ORDER BY prio, created_at, id"
        )

    for automation in automations:
        try:
            await run_tick(pool, automation, settings)
        except Exception as exc:
            log.error(
                "automation_run_tick_error",
                automation_id=str(automation["id"]),
                error=str(exc),
                exc_info=True,
            )

    try:
        await _purge_events(pool)
    except Exception as exc:
        log.error("automation_event_purge_failed", error=str(exc), exc_info=True)


async def worker_loop(pool: asyncpg.Pool, settings: object) -> None:
    tick_seconds: int = getattr(settings, "automation_tick_seconds", 60)
    log.info("automation_worker_started", tick_seconds=tick_seconds)
    while True:
        try:
            await tick(pool, settings)
        except Exception as exc:
            log.error("automation_worker_tick_failed", error=str(exc), exc_info=True)
        await asyncio.sleep(tick_seconds)
