import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, waitFor, fireEvent, within } from '@testing-library/react'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import '../lib/i18n'
import type { ListViewPlanItem, TemplateImportResult } from '../lib/listViewPlan'

vi.mock('../lib/api', async () => {
  const actual = await vi.importActual<typeof import('../lib/api')>('../lib/api')
  return { ...actual, api: { get: vi.fn(), post: vi.fn(), patch: vi.fn(), delete: vi.fn() } }
})

import { api, ApiError } from '../lib/api'
import { TypesAdmin } from '../pages/TypesAdmin'

const IMPORT_URL = '/workspaces/my-ws/templates/import'

/** Ligne de plan telle que la sérialise le serveur (toutes les clés présentes). */
function line(over: Partial<ListViewPlanItem> & Pick<ListViewPlanItem, 'block' | 'view' | 'plan'>): ListViewPlanItem {
  return {
    action: 'none', decision: null, document_id: null, document_slug: null,
    locally_modified: null, template_changed: null, ...over,
  }
}

function result(plan: ListViewPlanItem[], over: Partial<TemplateImportResult> = {}): TemplateImportResult {
  return { applied: false, no_op: true, adds: 0, soft_updates: 0, list_view_plan: plan, ...over }
}

/** Dry_run d'un rejeu : la vue « backlog » a été modifiée dans le bloc, « bugs »
 *  y a été supprimée. Le serveur annonce ses DÉFAUTS (keep / restore) : ce ne
 *  sont pas des réponses de l'utilisateur. */
const PLAN_WITH_QUESTIONS = [
  line({ block: 'epics', view: 'backlog', plan: 'ask_overwrite', action: 'kept', decision: 'keep',
    document_id: '6f1c2f9e-4f7b-4d8e-9a51-1f0c6c0b8a11', locally_modified: true, template_changed: false }),
  line({ block: 'epics', view: 'bugs', plan: 'ask_restore', action: 'restored', decision: 'restore' }),
  line({ block: 'roadmap', view: 'backlog', plan: 'skipped_manual' }),
  line({ block: 'docs', view: 'documentation', plan: 'unchanged',
    document_id: '0b7e3c55-8d0f-4a51-b3c2-7f9e2d1a4c66' }),
]

/** Workspace où `agile-basic` v6 est installé, à jour : « Réappliquer » s'offre. */
function mockInstalledWorkspace() {
  vi.mocked(api.get).mockImplementation((url: string) => {
    if (url === '/templates') {
      return Promise.resolve([{
        template: 'agile-basic', label: 'Projet agile', version: 6, path: 'agile-basic.yaml',
        concrete_types: 2, type_slugs: ['epic', 'feature'], blocks_count: 2,
        list_views: ['backlog', 'bugs'],
      }])
    }
    if (url === '/workspaces/my-ws/templates') {
      return Promise.resolve([{ template: 'agile-basic', version: 6, imported_at: '2026-12-09T08:00:00Z' }])
    }
    return Promise.resolve([
      { slug: 'epic', label: 'Epic', parent_slug: null, id: '1', source_template: 'agile-basic', properties: [] },
    ])
  })
}

/** Réponses du serveur : le dry_run rend `dryPlan`, l'import réel `applied`. */
function mockImport(dryPlan: ListViewPlanItem[], applied: TemplateImportResult) {
  vi.mocked(api.post).mockImplementation((_url: string, body: unknown) =>
    Promise.resolve((body as { dry_run?: boolean }).dry_run ? result(dryPlan) : applied),
  )
}

function renderPage() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={['/ws/my-ws/types']}>
        <Routes>
          <Route path="/ws/:wsSlug/types" element={<TypesAdmin />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

async function reapply() {
  fireEvent.click(await screen.findByTestId('tpl-reapply-agile-basic'))
  return screen.findByTestId('lv-questions-dialog')
}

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
    expect(api.post).toHaveBeenLastCalledWith(IMPORT_URL, { template: 'agile-basic', list_view_decisions: {} })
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

  it('des décisions refusées (422) s\'affichent dans le dialogue, qui reste ouvert', async () => {
    vi.mocked(api.post).mockImplementation((_url: string, body: unknown) =>
      (body as { dry_run?: boolean }).dry_run
        ? Promise.resolve(result(PLAN_WITH_QUESTIONS))
        : Promise.reject(new ApiError(422, {
          message: 'décisions de vues refusées',
          issues: ["bloc 'epics', vue 'bugs' : unchanged, aucune réponse attendue"],
        }, 'décisions de vues refusées')),
    )
    renderPage()
    await reapply()
    fireEvent.click(screen.getByTestId('lv-answer-epics:backlog:keep'))
    fireEvent.click(screen.getByTestId('lv-answer-epics:bugs:restore'))
    fireEvent.click(screen.getByTestId('lv-questions-confirm'))

    expect(await screen.findByTestId('lv-questions-dialog-error'))
      .toHaveTextContent("• bloc 'epics', vue 'bugs' : unchanged, aucune réponse attendue")
    expect(screen.getByTestId('lv-questions-dialog')).toBeInTheDocument()
    expect(screen.queryByTestId('import-feedback-error')).not.toBeInTheDocument()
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
