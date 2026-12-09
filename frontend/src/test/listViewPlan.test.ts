import { describe, it, expect } from 'vitest'
import i18n from '../lib/i18n'
import {
  buildDecisions,
  describeImportResult,
  missingCount,
  questionsOf,
  withAnswer,
  type ListViewPlanItem,
  type TemplateImportResult,
} from '../lib/listViewPlan'

/** Ligne de plan telle que la sérialise `ListViewPlanItemOut` : toutes les clés
 *  présentes, `null` quand le serveur n'a rien à dire. */
function item(over: Partial<ListViewPlanItem> & Pick<ListViewPlanItem, 'block' | 'view' | 'plan'>): ListViewPlanItem {
  return {
    action: 'none',
    decision: null,
    document_id: null,
    document_slug: null,
    locally_modified: null,
    template_changed: null,
    ...over,
  }
}

const PLAN: ListViewPlanItem[] = [
  item({ block: 'epics', view: 'backlog', plan: 'ask_overwrite', action: 'kept', decision: 'keep',
    document_id: '6f1c2f9e-4f7b-4d8e-9a51-1f0c6c0b8a11', locally_modified: true, template_changed: false }),
  item({ block: 'epics', view: 'bugs', plan: 'ask_restore', action: 'restored', decision: 'restore' }),
  item({ block: 'docs', view: 'documentation', plan: 'deposit', action: 'deposited' }),
  item({ block: 'docs', view: 'faq', plan: 'unchanged',
    document_id: '0b7e3c55-8d0f-4a51-b3c2-7f9e2d1a4c66' }),
  item({ block: 'roadmap', view: 'backlog', plan: 'skipped_manual' }),
]

describe('questionsOf', () => {
  it('ne retient que les vues qui appellent une réponse', () => {
    expect(questionsOf(PLAN).map((q) => `${q.block}/${q.view}`)).toEqual(['epics/backlog', 'epics/bugs'])
  })
})

describe('réponses vue par vue', () => {
  const questions = questionsOf(PLAN)

  it('rien n\'est répondu tant que l\'utilisateur n\'a pas choisi : le défaut du dry_run est ignoré', () => {
    // Le dry_run porte `decision: keep` / `restore` (défaut serveur) : ce n'est
    // pas une réponse de l'utilisateur.
    expect(missingCount(questions, {})).toBe(2)
    expect(buildDecisions(questions, {})).toBeNull()
  })

  it('une réponse manquante bloque la construction des décisions', () => {
    const answers = withAnswer({}, questions[0], 'overwrite')
    expect(missingCount(questions, answers)).toBe(1)
    expect(buildDecisions(questions, answers)).toBeNull()
  })

  it('une réponse qui ne s\'applique pas à la question ne compte pas', () => {
    // « remettre » n'est pas une réponse à une vue modifiée.
    const answers = { epics: { backlog: 'restore' as const, bugs: 'skip' as const } }
    expect(missingCount(questions, answers)).toBe(1)
    expect(buildDecisions(questions, answers)).toBeNull()
  })

  it('toutes les réponses données sont envoyées telles quelles, groupées par bloc', () => {
    let answers = withAnswer({}, questions[0], 'keep')
    answers = withAnswer(answers, questions[1], 'skip')
    expect(buildDecisions(questions, answers)).toEqual({ epics: { backlog: 'keep', bugs: 'skip' } })
  })

  it('withAnswer ne modifie pas l\'objet reçu', () => {
    const before = withAnswer({}, questions[0], 'keep')
    const after = withAnswer(before, questions[0], 'overwrite')
    expect(before).toEqual({ epics: { backlog: 'keep' } })
    expect(after).toEqual({ epics: { backlog: 'overwrite' } })
  })

  it('une réponse à une vue sans question n\'est jamais envoyée', () => {
    const answers = { epics: { backlog: 'keep' as const, bugs: 'restore' as const }, docs: { faq: 'overwrite' as const } }
    expect(buildDecisions(questions, answers)).toEqual({ epics: { backlog: 'keep', bugs: 'restore' } })
  })
})

describe('describeImportResult', () => {
  const t = i18n.t.bind(i18n)
  const base: TemplateImportResult = { applied: true, no_op: false, adds: 2, soft_updates: 1, list_view_plan: [] }

  it('sans vue : le message d\'avant, rien de plus', () => {
    expect(describeImportResult(base, t)).toBe('2 type(s) ajouté(s), 1 mise(s) à jour.')
  })

  it('dit ce qui a été déposé, écrasé, remis, gardé, laissé', () => {
    const msg = describeImportResult({
      ...base,
      list_view_plan: [
        item({ block: 'a', view: 'v1', plan: 'deposit', action: 'deposited' }),
        item({ block: 'b', view: 'v1', plan: 'deposit', action: 'deposited' }),
        item({ block: 'a', view: 'v2', plan: 'ask_overwrite', action: 'overwritten', decision: 'overwrite' }),
        item({ block: 'a', view: 'v3', plan: 'ask_restore', action: 'restored', decision: 'restore' }),
        item({ block: 'b', view: 'v2', plan: 'ask_overwrite', action: 'kept', decision: 'keep' }),
        item({ block: 'b', view: 'v3', plan: 'ask_restore', action: 'skipped', decision: 'skip' }),
        item({ block: 'c', view: 'v1', plan: 'unchanged' }),
      ],
    }, t)
    expect(msg).toContain('Vues de liste : 2 déposées, 1 écrasée, 1 remise, 1 gardée, 1 non remise, 1 inchangée.')
  })

  it('une vue faite main laissée intacte est nommée', () => {
    const msg = describeImportResult({
      ...base,
      list_view_plan: [item({ block: 'roadmap', view: 'backlog', plan: 'skipped_manual' })],
    }, t)
    expect(msg).toContain('Vue faite main laissée intacte : bloc « roadmap », vue « backlog ».')
  })

  it('rejeu sans aucune écriture : « déjà à jour »', () => {
    const msg = describeImportResult({
      ...base, applied: false, no_op: true, adds: 0, soft_updates: 0,
      list_view_plan: [item({ block: 'a', view: 'v1', plan: 'unchanged' })],
    }, t)
    expect(msg.split('\n')[0]).toBe('Déjà à jour — aucune modification.')
  })

  it('rejeu qui réécrit des vues : ne prétend pas « aucune modification »', () => {
    const msg = describeImportResult({
      ...base, applied: false, no_op: true, adds: 0, soft_updates: 0,
      list_view_plan: [item({ block: 'a', view: 'v1', plan: 'ask_restore', action: 'restored', decision: 'restore' })],
    }, t)
    expect(msg).not.toContain('aucune modification')
    expect(msg.split('\n')[0]).toBe('Types déjà à jour.')
    expect(msg).toContain('1 remise')
  })
})
