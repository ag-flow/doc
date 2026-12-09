/**
 * Plan de dépôt des vues de liste d'un template (ticket T5) — contrat de
 * `POST /workspaces/{ws}/templates/import` et logique pure des questions.
 *
 * Miroir front de `templates/list_view_plan.py` : une ligne par bloc × vue, une
 * question pour `ask_overwrite` (vue différente) et `ask_restore` (vue
 * supprimée). Le serveur applique un DÉFAUT quand une réponse manque (garder,
 * remettre) : l'interface ne doit jamais le laisser répondre à la place de
 * l'utilisateur — d'où des décisions construites seulement quand TOUTES les
 * questions ont une réponse choisie, et l'import envoyé avec
 * `require_list_view_decisions: true` : si la situation change entre l'analyse
 * et l'import, le serveur refuse au lieu de trancher une question nouvelle.
 */

import type { TFunction } from 'i18next'

export type ListViewPlanKind = 'deposit' | 'unchanged' | 'ask_overwrite' | 'ask_restore' | 'skipped_manual'
export type ListViewAction = 'deposited' | 'overwritten' | 'restored' | 'kept' | 'skipped' | 'none'
export type ListViewDecision = 'overwrite' | 'keep' | 'restore' | 'skip'
/** {slug de bloc: {slug de vue: décision}} — la forme exacte de `list_view_decisions`. */
export type ListViewDecisions = Record<string, Record<string, ListViewDecision>>

/** Une ligne de `list_view_plan` (`ListViewPlanItemOut`) : toutes les clés sont
 *  sérialisées, à `null` quand le serveur n'a rien à en dire. */
export interface ListViewPlanItem {
  block: string
  view: string
  plan: ListViewPlanKind
  /** Action faite — ou qui le serait en dry_run, avec les décisions fournies. */
  action: ListViewAction
  /** Réponse retenue, DONNÉE OU PAR DÉFAUT : jamais une réponse de l'utilisateur. */
  decision: ListViewDecision | null
  document_id: string | null
  document_slug: string | null
  /** Renseignés pour `ask_overwrite` : de quel côté vient la différence. */
  locally_modified: boolean | null
  template_changed: boolean | null
}

/** Réponse de l'import (`ImportResultOut`), dry_run compris. */
export interface TemplateImportResult {
  applied: boolean
  no_op: boolean
  adds: number
  soft_updates: number
  list_view_plan: ListViewPlanItem[]
}

export type ListViewQuestion = ListViewPlanItem & { plan: 'ask_overwrite' | 'ask_restore' }

/** Corps (`detail`) du refus 422 d'un import envoyé avec
 *  `require_list_view_decisions` : questions sans réponse, ou réponse qui ne
 *  s'applique plus (`message` le dit). Rien n'a été écrit. */
export interface ListViewDecisionsRefusal {
  message: string
  issues: string[]
  /** Questions auxquelles aucune réponse n'a été donnée. */
  unanswered: { block: string; view: string; plan: ListViewQuestion['plan'] }[]
  /** Plan courant ; rien n'est appliqué (`action: 'none'`, `decision: null`). */
  list_view_plan: ListViewPlanItem[]
}

/** Réponses admises par question, dans l'ordre d'affichage — aucun n'est un défaut. */
export const QUESTION_CHOICES: Record<ListViewQuestion['plan'], readonly ListViewDecision[]> = {
  ask_overwrite: ['overwrite', 'keep'],
  ask_restore: ['restore', 'skip'],
}

export function isQuestion(item: ListViewPlanItem): item is ListViewQuestion {
  return item.plan === 'ask_overwrite' || item.plan === 'ask_restore'
}

export function questionsOf(plan: ListViewPlanItem[]): ListViewQuestion[] {
  return plan.filter(isQuestion)
}

/** Réponse choisie pour une question ; une valeur qui ne s'y applique pas ne compte pas. */
export function answerOf(answers: ListViewDecisions, q: ListViewQuestion): ListViewDecision | null {
  const answer = answers[q.block]?.[q.view]
  return answer !== undefined && QUESTION_CHOICES[q.plan].includes(answer) ? answer : null
}

/** Pose une réponse sans modifier l'objet reçu (état React). */
export function withAnswer(
  answers: ListViewDecisions,
  q: ListViewQuestion,
  decision: ListViewDecision,
): ListViewDecisions {
  return { ...answers, [q.block]: { ...answers[q.block], [q.view]: decision } }
}

export function missingCount(questions: ListViewQuestion[], answers: ListViewDecisions): number {
  return questions.filter((q) => answerOf(answers, q) === null).length
}

/** `list_view_decisions` à envoyer : TOUTES les réponses, et seulement elles ;
 *  `null` tant qu'une question reste sans réponse. */
export function buildDecisions(
  questions: ListViewQuestion[],
  answers: ListViewDecisions,
): ListViewDecisions | null {
  const out: ListViewDecisions = {}
  for (const q of questions) {
    const answer = answerOf(answers, q)
    if (answer === null) return null
    out[q.block] = { ...out[q.block], [q.view]: answer }
  }
  return out
}

/**
 * Réponses reprises quand la situation a changé et que le plan est rafraîchi :
 * une réponse reste si la MÊME question se pose encore — même bloc, même vue,
 * même type de question — et disparaît sinon. Une question nouvelle reste sans
 * réponse : rien n'est jamais présélectionné à la place de l'utilisateur.
 */
export function carryOverAnswers(
  previous: ListViewQuestion[],
  answers: ListViewDecisions,
  fresh: ListViewPlanItem[],
): ListViewDecisions {
  let carried: ListViewDecisions = {}
  for (const q of questionsOf(fresh)) {
    const asked = previous.find((p) => p.block === q.block && p.view === q.view && p.plan === q.plan)
    const answer = asked ? answerOf(answers, asked) : null
    if (answer !== null) carried = withAnswer(carried, q, answer)
  }
  return carried
}

/** Refus 422 qui porte le plan courant (`ListViewDecisionsRefusal`) : la situation
 *  a changé depuis l'analyse, les questions sont à reposer. Reconnu à sa forme,
 *  jamais au texte de son message. */
export function isStalePlanRefusal(err: unknown): boolean {
  if (typeof err !== 'object' || err === null) return false
  const { status, detail } = err as { status?: unknown; detail?: unknown }
  return status === 422
    && typeof detail === 'object' && detail !== null
    && Array.isArray((detail as Partial<ListViewDecisionsRefusal>).list_view_plan)
}

/** Ordre des catégories du message de résultat ; `unchanged` vient du plan
 *  (aucune action), les autres de l'action faite. */
const RESULT_ORDER = ['deposited', 'overwritten', 'restored', 'kept', 'skipped', 'unchanged'] as const
const WRITES: ReadonlySet<ListViewAction> = new Set(['deposited', 'overwritten', 'restored'])

/** Message de fin d'import : types, puis ce qui est arrivé aux vues, puis chaque
 *  vue faite main laissée intacte (elle n'a pas reçu la vue du template). */
export function describeImportResult(result: TemplateImportResult, t: TFunction): string {
  const plan = result.list_view_plan
  const counts = new Map<string, number>()
  for (const item of plan) {
    const key = item.plan === 'unchanged' ? 'unchanged' : item.action
    counts.set(key, (counts.get(key) ?? 0) + 1)
  }
  // Un rejeu (no_op côté types) peut réécrire des vues : « aucune modification »
  // serait faux.
  const wroteViews = plan.some((item) => WRITES.has(item.action))
  const lines = [
    !result.no_op
      ? t('tpl.importSuccess', { adds: result.adds, updates: result.soft_updates })
      : wroteViews ? t('tpl.importTypesNoOp') : t('tpl.importNoOp'),
  ]
  const parts = RESULT_ORDER
    .filter((key) => (counts.get(key) ?? 0) > 0)
    .map((key) => t(`tpl.viewResult.${key}`, { count: counts.get(key) }))
  if (parts.length > 0) lines.push(t('tpl.viewResult.summary', { parts: parts.join(', ') }))
  for (const item of plan) {
    if (item.plan === 'skipped_manual') {
      lines.push(t('tpl.viewResult.manual', { block: item.block, view: item.view }))
    }
  }
  return lines.join('\n')
}
