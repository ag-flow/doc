import { describe, it, expect, vi, beforeEach } from 'vitest'
import { screen, waitFor, fireEvent, within } from '@testing-library/react'
import '../lib/i18n'

vi.mock('../lib/api', async () => {
  const actual = await vi.importActual<typeof import('../lib/api')>('../lib/api')
  return { ...actual, api: { get: vi.fn(), post: vi.fn(), patch: vi.fn(), delete: vi.fn() } }
})

import { api, ApiError } from '../lib/api'
import type { ListViewDecisionsRefusal, ListViewPlanItem, TemplateImportResult } from '../lib/listViewPlan'
import {
  IMPORT_URL, PLAN_WITH_QUESTIONS, line, mockImport, mockInstalledWorkspace, reapply, renderPage, result,
} from './templateImportHarness'

const STRICT = { require_list_view_decisions: true }
const CHANGED = 'La situation a changé depuis l\'analyse : vérifiez les questions.'

/** Refus 422 du serveur sous `require_list_view_decisions` : plan courant sans
 *  décision ni action (rien n'est appliqué), questions sans réponse listées. */
function refusal(over: Partial<ListViewDecisionsRefusal> & Pick<ListViewDecisionsRefusal, 'list_view_plan'>) {
  const detail: ListViewDecisionsRefusal = {
    message: 'questions de vues sans réponse', issues: [], unanswered: [], ...over,
  }
  return new ApiError(422, detail, detail.message)
}

/** Sans décision ni action : la forme d'une ligne du plan porté par un refus. */
const bare = (plan: ListViewPlanItem[]) => plan.map((i) => ({ ...i, action: 'none' as const, decision: null }))

/** Le serveur répond dans l'ordre donné, un appel après l'autre. */
function sequence(...answers: (TemplateImportResult | ApiError)[]) {
  const queue = [...answers]
  vi.mocked(api.post).mockImplementation(() => {
    const next = queue.shift()
    if (next === undefined) throw new Error('appel inattendu')
    return next instanceof ApiError ? Promise.reject(next) : Promise.resolve(next)
  })
}

/** Après l'analyse : « bugs » a été remise puis modifiée par quelqu'un (la
 *  question change de type), « documentation » supprimée (question nouvelle). */
const FRESH = [
  line({ block: 'epics', view: 'backlog', plan: 'ask_overwrite', action: 'kept', decision: 'keep',
    locally_modified: true, template_changed: false }),
  line({ block: 'epics', view: 'bugs', plan: 'ask_overwrite', action: 'kept', decision: 'keep',
    locally_modified: true, template_changed: false }),
  line({ block: 'docs', view: 'documentation', plan: 'ask_restore', action: 'restored', decision: 'restore' }),
]

const checked = (dialog: HTMLElement) =>
  within(dialog).getAllByRole('radio').filter((r) => (r as HTMLInputElement).checked)
    .map((r) => r.getAttribute('data-testid'))

describe('TypesAdmin — la situation change entre l\'analyse et l\'import', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    mockInstalledWorkspace()
  })

  it('refus : nouveau dry_run, réponses encore valables gardées, les autres vidées, rien de présélectionné', async () => {
    sequence(
      result(PLAN_WITH_QUESTIONS),
      refusal({
        message: 'décisions de vues refusées',
        issues: ["bloc 'epics', vue 'bugs' : 'skip' ne s'applique pas à ask_overwrite (attendu : keep ou overwrite)",
          "bloc 'docs', vue 'documentation' : ask_restore, réponse attendue (restore ou skip)"],
        unanswered: [{ block: 'docs', view: 'documentation', plan: 'ask_restore' }],
        list_view_plan: bare(FRESH),
      }),
      result(FRESH),
      result([]),
    )
    renderPage()
    await reapply()
    fireEvent.click(screen.getByTestId('lv-answer-epics:backlog:keep'))
    fireEvent.click(screen.getByTestId('lv-answer-epics:bugs:skip'))
    fireEvent.click(screen.getByTestId('lv-questions-confirm'))

    expect(await screen.findByTestId('lv-questions-changed')).toHaveTextContent(CHANGED)
    expect(api.post).toHaveBeenCalledTimes(3)
    expect(api.post).toHaveBeenLastCalledWith(IMPORT_URL, { template: 'agile-basic', dry_run: true })
    const dialog = screen.getByTestId('lv-questions-dialog')
    expect(within(dialog).getByTestId('lv-question-docs:documentation')).toBeInTheDocument()
    expect(checked(dialog)).toEqual(['lv-answer-epics:backlog:keep'])
    expect(screen.getByTestId('lv-questions-confirm')).toBeDisabled()
    expect(dialog).toHaveTextContent('2 questions sans réponse')
    expect(screen.queryByTestId('lv-questions-dialog-error')).not.toBeInTheDocument()

    fireEvent.click(screen.getByTestId('lv-answer-epics:bugs:keep'))
    fireEvent.click(screen.getByTestId('lv-answer-docs:documentation:restore'))
    fireEvent.click(screen.getByTestId('lv-questions-confirm'))
    await waitFor(() => expect(api.post).toHaveBeenLastCalledWith(IMPORT_URL, {
      template: 'agile-basic',
      list_view_decisions: { epics: { backlog: 'keep', bugs: 'keep' }, docs: { documentation: 'restore' } },
      ...STRICT,
    }))
    expect(await screen.findByTestId('import-feedback-success')).toBeInTheDocument()
  })

  it('import sans question : la question apparue entre-temps n\'est pas tranchée, elle est posée', async () => {
    const deposit = line({ block: 'epics', view: 'backlog', plan: 'deposit', action: 'deposited' })
    const deleted = line({ block: 'epics', view: 'bugs', plan: 'ask_restore', action: 'restored', decision: 'restore' })
    sequence(
      result([deposit]),
      refusal({
        issues: ["bloc 'epics', vue 'bugs' : ask_restore, réponse attendue (restore ou skip)"],
        unanswered: [{ block: 'epics', view: 'bugs', plan: 'ask_restore' }],
        list_view_plan: bare([deposit, deleted]),
      }),
      result([deposit, deleted]),
    )
    renderPage()
    fireEvent.click(await screen.findByTestId('tpl-reapply-agile-basic'))

    const dialog = await screen.findByTestId('lv-questions-dialog')
    expect(within(dialog).getByTestId('lv-questions-changed')).toHaveTextContent(CHANGED)
    expect(api.post).toHaveBeenNthCalledWith(2, IMPORT_URL, {
      template: 'agile-basic', list_view_decisions: {}, ...STRICT,
    })
    expect(within(dialog).getByTestId('lv-question-epics:bugs')).toBeInTheDocument()
    expect(checked(dialog)).toEqual([])
    expect(screen.getByTestId('lv-questions-confirm')).toBeDisabled()
    expect(api.post).toHaveBeenCalledTimes(3)
    expect(screen.queryByTestId('import-feedback-error')).not.toBeInTheDocument()
  })

  it('plus aucune question après la nouvelle analyse : le dialogue le dit, l\'import attend la confirmation', async () => {
    const settled = [
      line({ block: 'epics', view: 'backlog', plan: 'unchanged' }),
      line({ block: 'epics', view: 'bugs', plan: 'unchanged' }),
    ]
    sequence(
      result(PLAN_WITH_QUESTIONS),
      refusal({
        message: 'décisions de vues refusées',
        issues: ["bloc 'epics', vue 'backlog' : unchanged, aucune réponse attendue",
          "bloc 'epics', vue 'bugs' : unchanged, aucune réponse attendue"],
        list_view_plan: bare(settled),
      }),
      result(settled),
      result([]),
    )
    renderPage()
    await reapply()
    fireEvent.click(screen.getByTestId('lv-answer-epics:backlog:overwrite'))
    fireEvent.click(screen.getByTestId('lv-answer-epics:bugs:restore'))
    fireEvent.click(screen.getByTestId('lv-questions-confirm'))

    await screen.findByTestId('lv-questions-changed')
    const dialog = screen.getByTestId('lv-questions-dialog')
    expect(dialog).toHaveTextContent('Plus aucune question ne se pose')
    expect(within(dialog).queryAllByRole('radio')).toHaveLength(0)
    expect(api.post).toHaveBeenCalledTimes(3)
    fireEvent.click(screen.getByTestId('lv-questions-confirm'))
    await waitFor(() => expect(api.post).toHaveBeenLastCalledWith(IMPORT_URL, {
      template: 'agile-basic', list_view_decisions: {}, ...STRICT,
    }))
  })

  it('la nouvelle analyse échoue : le dialogue se ferme, l\'erreur s\'affiche dans la page', async () => {
    sequence(
      result(PLAN_WITH_QUESTIONS),
      refusal({ list_view_plan: bare(FRESH), unanswered: [{ block: 'docs', view: 'documentation', plan: 'ask_restore' }] }),
      new ApiError(422, { message: 'conflits bloquants', conflicts: [{ path: 'epic.statut', detail: 'type changé' }] },
        'conflits bloquants'),
    )
    renderPage()
    await reapply()
    fireEvent.click(screen.getByTestId('lv-answer-epics:backlog:keep'))
    fireEvent.click(screen.getByTestId('lv-answer-epics:bugs:skip'))
    fireEvent.click(screen.getByTestId('lv-questions-confirm'))

    expect(await screen.findByTestId('import-feedback-error')).toHaveTextContent('conflits bloquants')
    expect(screen.queryByTestId('lv-questions-dialog')).not.toBeInTheDocument()
  })
})

describe('TypesAdmin — tout import réel exige les réponses', () => {
  beforeEach(() => vi.clearAllMocks())

  it('premier import par la modale', async () => {
    mockInstalledWorkspace()
    mockImport([line({ block: 'epics', view: 'backlog', plan: 'deposit', action: 'deposited' })], result([], { no_op: false }))
    renderPage()
    fireEvent.click(await screen.findByTestId('import-template-btn'))
    await screen.findByText('Projet agile (v6) — agile-basic')
    fireEvent.change(screen.getByTestId('template-select'), { target: { value: 'agile-basic' } })
    fireEvent.click(screen.getByTestId('confirm-import-tpl-btn'))
    await waitFor(() => expect(api.post).toHaveBeenLastCalledWith(IMPORT_URL, {
      template: 'agile-basic', list_view_decisions: {}, ...STRICT,
    }))
  })

  it('mise à jour vers une version plus récente', async () => {
    mockInstalledWorkspace(7)
    mockImport(PLAN_WITH_QUESTIONS, result([]))
    renderPage()
    fireEvent.click(await screen.findByTestId('tpl-update-agile-basic'))
    await screen.findByTestId('lv-questions-dialog')
    fireEvent.click(screen.getByTestId('lv-answer-epics:backlog:overwrite'))
    fireEvent.click(screen.getByTestId('lv-answer-epics:bugs:skip'))
    fireEvent.click(screen.getByTestId('lv-questions-confirm'))
    await waitFor(() => expect(api.post).toHaveBeenLastCalledWith(IMPORT_URL, {
      template: 'agile-basic', list_view_decisions: { epics: { backlog: 'overwrite', bugs: 'skip' } }, ...STRICT,
    }))
  })
})
