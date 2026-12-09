import { describe, it, expect, vi, beforeEach } from 'vitest'
import { screen, waitFor, fireEvent, within } from '@testing-library/react'
import '../lib/i18n'

vi.mock('../lib/api', async () => {
  const actual = await vi.importActual<typeof import('../lib/api')>('../lib/api')
  return { ...actual, api: { get: vi.fn(), post: vi.fn(), patch: vi.fn(), delete: vi.fn() } }
})

import { api, ApiError } from '../lib/api'
import {
  IMPORT_URL, PLAN_WITH_QUESTIONS, line, mockImport, mockInstalledWorkspace, reapply, renderPage, result,
} from './templateImportHarness'

/** L'import réel part toujours avec ce drapeau : aucun défaut serveur ne répond
 *  à la place de l'utilisateur (le dry_run, lui, n'en a pas besoin). */
const STRICT = { require_list_view_decisions: true }

describe('TypesAdmin — import avec questions vue par vue', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    mockInstalledWorkspace()
  })

  it('réappliquer un template installé : dry_run d\'abord, une question par bloc × vue, rien de présélectionné', async () => {
    mockImport(PLAN_WITH_QUESTIONS, result([]))
    renderPage()
    const dialog = await reapply()

    expect(api.post).toHaveBeenCalledTimes(1)
    expect(api.post).toHaveBeenCalledWith(IMPORT_URL, { template: 'agile-basic', dry_run: true })
    expect(within(dialog).getByTestId('lv-question-epics:backlog')).toHaveTextContent('Modifiée dans le bloc')
    expect(within(dialog).getByTestId('lv-question-epics:bugs')).toHaveTextContent('Supprimée du bloc')
    // Aucun choix d'office, malgré les défauts annoncés par le dry_run.
    for (const radio of within(dialog).getAllByRole('radio')) expect(radio).not.toBeChecked()
    expect(screen.getByTestId('lv-questions-confirm')).toBeDisabled()
    expect(dialog).toHaveTextContent('2 questions sans réponse')
  })

  it('l\'import reste bloqué tant qu\'une réponse manque', async () => {
    mockImport(PLAN_WITH_QUESTIONS, result([]))
    renderPage()
    await reapply()
    fireEvent.click(screen.getByTestId('lv-answer-epics:backlog:keep'))
    expect(screen.getByTestId('lv-questions-confirm')).toBeDisabled()
    fireEvent.click(screen.getByTestId('lv-questions-confirm'))
    expect(api.post).toHaveBeenCalledTimes(1)
  })

  it('« non » est envoyé tel quel : garder, ne pas remettre', async () => {
    mockImport(PLAN_WITH_QUESTIONS, result([
      line({ block: 'epics', view: 'backlog', plan: 'ask_overwrite', action: 'kept', decision: 'keep' }),
      line({ block: 'epics', view: 'bugs', plan: 'ask_restore', action: 'skipped', decision: 'skip' }),
    ]))
    renderPage()
    await reapply()
    fireEvent.click(screen.getByTestId('lv-answer-epics:backlog:keep'))
    fireEvent.click(screen.getByTestId('lv-answer-epics:bugs:skip'))
    fireEvent.click(screen.getByTestId('lv-questions-confirm'))

    await waitFor(() => expect(api.post).toHaveBeenCalledTimes(2))
    expect(api.post).toHaveBeenLastCalledWith(IMPORT_URL, {
      template: 'agile-basic',
      list_view_decisions: { epics: { backlog: 'keep', bugs: 'skip' } },
      ...STRICT,
    })
    expect(await screen.findByTestId('import-feedback-success')).toHaveTextContent('1 gardée, 1 non remise')
    expect(screen.queryByTestId('lv-questions-dialog')).not.toBeInTheDocument()
  })

  it('« oui » est envoyé tel quel : écraser, remettre', async () => {
    mockImport(PLAN_WITH_QUESTIONS, result([
      line({ block: 'epics', view: 'backlog', plan: 'ask_overwrite', action: 'overwritten', decision: 'overwrite' }),
      line({ block: 'epics', view: 'bugs', plan: 'ask_restore', action: 'restored', decision: 'restore' }),
    ]))
    renderPage()
    await reapply()
    fireEvent.click(screen.getByTestId('lv-answer-epics:backlog:overwrite'))
    fireEvent.click(screen.getByTestId('lv-answer-epics:bugs:restore'))
    fireEvent.click(screen.getByTestId('lv-questions-confirm'))

    await waitFor(() => expect(api.post).toHaveBeenLastCalledWith(IMPORT_URL, {
      template: 'agile-basic',
      list_view_decisions: { epics: { backlog: 'overwrite', bugs: 'restore' } },
      ...STRICT,
    }))
    expect(await screen.findByTestId('import-feedback-success')).toHaveTextContent('1 écrasée, 1 remise')
  })

  it('le dialogue montre aussi, pour information, les vues sans question', async () => {
    mockImport(PLAN_WITH_QUESTIONS, result([]))
    renderPage()
    const dialog = await reapply()
    expect(within(dialog).getByTestId('lv-info-roadmap:backlog'))
      .toHaveTextContent('une vue faite main porte ce nom dans le bloc : laissée intacte')
    expect(within(dialog).getByTestId('lv-info-docs:documentation')).toHaveTextContent('identique au template')
  })

  it('annuler n\'importe rien', async () => {
    mockImport(PLAN_WITH_QUESTIONS, result([]))
    renderPage()
    await reapply()
    fireEvent.click(within(screen.getByTestId('lv-questions-dialog')).getByText('Annuler'))
    expect(screen.queryByTestId('lv-questions-dialog')).not.toBeInTheDocument()
    expect(api.post).toHaveBeenCalledTimes(1)
  })

  it('aucun dialogue quand le plan n\'a aucune question : import en un clic, résultat détaillé', async () => {
    const plan = [
      line({ block: 'epics', view: 'backlog', plan: 'deposit', action: 'deposited' }),
      line({ block: 'roadmap', view: 'bugs', plan: 'skipped_manual' }),
    ]
    mockImport(plan, result([{ ...plan[0], document_id: '9a0d3c1e-2b4f-4c6d-8e7f-a1b2c3d4e5f6', document_slug: 'backlog' }, plan[1]]))
    renderPage()
    fireEvent.click(await screen.findByTestId('tpl-reapply-agile-basic'))

    const feedback = await screen.findByTestId('import-feedback-success')
    expect(screen.queryByTestId('lv-questions-dialog')).not.toBeInTheDocument()
    expect(api.post).toHaveBeenCalledTimes(2)
    expect(api.post).toHaveBeenLastCalledWith(IMPORT_URL, {
      template: 'agile-basic', list_view_decisions: {}, ...STRICT,
    })
    expect(feedback).toHaveTextContent('1 déposée')
    expect(feedback).toHaveTextContent('Vue faite main laissée intacte : bloc « roadmap », vue « bugs ».')
  })

  it('un refus objet du serveur s\'affiche lisiblement (message, fichier, problèmes)', async () => {
    vi.mocked(api.post).mockRejectedValue(new ApiError(422, {
      message: "vue 'backlog' invalide dans agile-basic.views/backlog.yaml — corrigez ce fichier : levels requis",
      file: 'agile-basic.views/backlog.yaml',
      issues: ['levels requis'],
    }, "vue 'backlog' invalide dans agile-basic.views/backlog.yaml — corrigez ce fichier : levels requis"))
    renderPage()
    fireEvent.click(await screen.findByTestId('tpl-reapply-agile-basic'))

    const feedback = await screen.findByTestId('import-feedback-error')
    expect(feedback).toHaveTextContent('Fichier : agile-basic.views/backlog.yaml')
    expect(feedback).toHaveTextContent('• levels requis')
    expect(feedback).not.toHaveTextContent('[object Object]')
  })

  it('un autre refus de l\'import réel s\'affiche dans le dialogue, qui reste ouvert avec les réponses', async () => {
    // `detail` chaîne : le client en fait aussi le message de l'erreur (cf. `ensureOk`).
    const concurrent = "import concurrent du template 'agile-basic' sur le workspace 'my-ws' :"
      + " vues déjà déposées, rejouer l'import"
    vi.mocked(api.post).mockImplementation((_url: string, body: unknown) =>
      (body as { dry_run?: boolean }).dry_run
        ? Promise.resolve(result(PLAN_WITH_QUESTIONS))
        : Promise.reject(new ApiError(409, concurrent, concurrent)),
    )
    renderPage()
    await reapply()
    fireEvent.click(screen.getByTestId('lv-answer-epics:backlog:keep'))
    fireEvent.click(screen.getByTestId('lv-answer-epics:bugs:restore'))
    fireEvent.click(screen.getByTestId('lv-questions-confirm'))

    expect(await screen.findByTestId('lv-questions-dialog-error')).toHaveTextContent('rejouer l\'import')
    expect(screen.getByTestId('lv-answer-epics:backlog:keep')).toBeChecked()
    expect(screen.getByTestId('lv-answer-epics:bugs:restore')).toBeChecked()
    expect(screen.queryByTestId('import-feedback-error')).not.toBeInTheDocument()
    // Pas une situation changée : aucun nouveau dry_run.
    expect(api.post).toHaveBeenCalledTimes(2)
  })
})

describe('TypesAdmin — modal d\'import', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    mockInstalledWorkspace()
  })

  it('montre les vues que le template cite, et passe par le dry_run', async () => {
    mockImport(PLAN_WITH_QUESTIONS, result([]))
    renderPage()
    fireEvent.click(await screen.findByTestId('import-template-btn'))
    await screen.findByText('Projet agile (v6) — agile-basic')
    fireEvent.change(screen.getByTestId('template-select'), { target: { value: 'agile-basic' } })
    const views = screen.getByTestId('import-tpl-views')
    expect(views).toHaveTextContent('backlog')
    expect(views).toHaveTextContent('bugs')

    fireEvent.click(screen.getByTestId('confirm-import-tpl-btn'))
    expect(await screen.findByTestId('lv-questions-dialog')).toBeInTheDocument()
    expect(api.post).toHaveBeenCalledWith(IMPORT_URL, { template: 'agile-basic', dry_run: true })
  })

  it('le bouton de mise à jour suit le même parcours que la réapplication', async () => {
    vi.mocked(api.get).mockImplementation((url: string) => {
      if (url === '/templates') {
        return Promise.resolve([{
          template: 'agile-basic', label: 'Projet agile', version: 7, path: 'agile-basic.yaml',
          concrete_types: 2, type_slugs: ['epic'], blocks_count: 2, list_views: ['backlog'],
        }])
      }
      if (url === '/workspaces/my-ws/templates') {
        return Promise.resolve([{ template: 'agile-basic', version: 6, imported_at: '2026-12-09T08:00:00Z' }])
      }
      return Promise.resolve([
        { slug: 'epic', label: 'Epic', parent_slug: null, id: '1', source_template: 'agile-basic', properties: [] },
      ])
    })
    mockImport(PLAN_WITH_QUESTIONS, result([]))
    renderPage()
    fireEvent.click(await screen.findByTestId('tpl-update-agile-basic'))
    expect(await screen.findByTestId('lv-questions-dialog')).toBeInTheDocument()
    // Une mise à jour disponible remplace la réapplication : un seul bouton.
    expect(screen.queryByTestId('tpl-reapply-agile-basic')).not.toBeInTheDocument()
  })
})
