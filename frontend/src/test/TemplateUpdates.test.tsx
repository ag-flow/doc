import { render, screen, waitFor, fireEvent, within } from '@testing-library/react'
import { vi, describe, it, expect, beforeEach } from 'vitest'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import '../lib/i18n'
import { TemplateUpdatesButton } from '../components/templates/TemplateUpdatesButton'
import { api, ApiError } from '../lib/api'
import {
  countStatus,
  groupByWorkspace,
  readyRefs,
  type TemplateUpdateItem,
  type TemplateUpdateResult,
} from '../lib/templateUpdates'

vi.mock('../lib/api', async () => {
  const actual = await vi.importActual<typeof import('../lib/api')>('../lib/api')
  return {
    ...actual,
    api: { get: vi.fn(), post: vi.fn(), patch: vi.fn(), delete: vi.fn() },
  }
})

const CANDIDATES: TemplateUpdateItem[] = [
  { workspace: 'alpha', workspace_label: 'Alpha', template: 'agile', template_label: 'Agile',
    from_version: 1, to_version: 3 },
  { workspace: 'alpha', workspace_label: 'Alpha', template: 'kanban', template_label: 'Kanban',
    from_version: 2, to_version: 4 },
  { workspace: 'beta', workspace_label: 'Beta', template: 'agile', template_label: 'Agile',
    from_version: 2, to_version: 3 },
]

function result(
  base: TemplateUpdateItem,
  over: Partial<TemplateUpdateResult>,
): TemplateUpdateResult {
  return { ...base, status: 'ready', reason: null, adds: 0, soft_updates: 0, untouched_views: [], ...over }
}

/** L'aperçu : une prête avec vue gardée, une bloquée, une prête dans un autre workspace. */
const PREVIEW: TemplateUpdateResult[] = [
  result(CANDIDATES[0], {
    adds: 2,
    untouched_views: [{ block: 'backlog', view: 'mes-epics', situation: 'modified' }],
  }),
  result(CANDIDATES[1], { status: 'blocked', reason: 'conflits bloquants : type carte' }),
  result(CANDIDATES[2], {}),
]

/** Le bilan : la première mise à jour, la seconde ignorée car changée depuis l'aperçu. */
const REPORT: TemplateUpdateResult[] = [
  result(CANDIDATES[0], { status: 'updated', adds: 2 }),
  result(CANDIDATES[2], { status: 'skipped', reason: "changé depuis l'aperçu" }),
]

function route(preview: TemplateUpdateResult[] | Error, candidates = CANDIDATES) {
  vi.mocked(api.get).mockImplementation(async (path: string) => {
    if (path === '/me/template-updates') return candidates
    if (path === '/me/template-updates/preview') {
      if (preview instanceof Error) throw preview
      return preview
    }
    throw new Error(`route inattendue : ${path}`)
  })
}

function renderButton() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={qc}>
      <TemplateUpdatesButton />
    </QueryClientProvider>,
  )
}

async function openDialog() {
  fireEvent.click(await screen.findByTestId('tpl-updates-btn'))
  return screen.findByTestId('tpl-updates-dialog')
}

beforeEach(() => vi.clearAllMocks())

describe('helpers de la mise à jour groupée', () => {
  it("readyRefs ne garde que les entrées prêtes, réduites à ce que le serveur revérifie", () => {
    expect(readyRefs(PREVIEW)).toEqual([
      { workspace: 'alpha', template: 'agile', from_version: 1, to_version: 3 },
      { workspace: 'beta', template: 'agile', from_version: 2, to_version: 3 },
    ])
    expect(readyRefs([])).toEqual([])
  })

  it("groupByWorkspace garde l'ordre du serveur et retombe sur le slug sans libellé", () => {
    const groups = groupByWorkspace([
      ...PREVIEW,
      result(CANDIDATES[0], { workspace: 'gamma', workspace_label: null, status: 'skipped' }),
    ])
    expect(groups.map((g) => [g.workspace, g.label, g.results.length])).toEqual([
      ['alpha', 'Alpha', 2],
      ['beta', 'Beta', 1],
      ['gamma', 'gamma', 1],
    ])
  })

  it('countStatus compte par statut', () => {
    expect(countStatus(REPORT, 'updated')).toBe(1)
    expect(countStatus(REPORT, 'skipped')).toBe(1)
    expect(countStatus(REPORT, 'failed')).toBe(0)
  })
})

describe('TemplateUpdatesButton', () => {
  it("n'apparaît pas sans mise à jour candidate", async () => {
    route([], [])
    renderButton()
    await waitFor(() => expect(api.get).toHaveBeenCalledWith('/me/template-updates'))
    expect(screen.queryByTestId('tpl-updates-btn')).not.toBeInTheDocument()
  })

  it('affiche le nombre de mises à jour candidates', async () => {
    route(PREVIEW)
    renderButton()
    expect(await screen.findByTestId('tpl-updates-btn')).toHaveTextContent(
      'Mettre à jour mes templates (3)',
    )
    // Le décompte seul ne lance aucune analyse : c'est la fenêtre qui la demande.
    expect(api.get).not.toHaveBeenCalledWith('/me/template-updates/preview')
  })

  it("aperçu, confirmation des seules entrées prêtes, puis bilan", async () => {
    route(PREVIEW)
    vi.mocked(api.post).mockResolvedValue(REPORT)
    renderButton()
    const dialog = await openDialog()

    const alpha = await within(dialog).findByTestId('tpl-updates-ws-alpha')
    const agile = within(alpha).getByTestId('tpl-update-alpha-agile')
    expect(agile).toHaveTextContent('v1 → v3')
    expect(agile).toHaveTextContent('Prête')
    expect(agile).toHaveTextContent('2 éléments ajoutés')
    expect(within(agile).getByTestId('tpl-untouched-backlog:mes-epics')).toHaveTextContent(
      'Vue « mes-epics » du bloc « backlog » modifiée localement : gardée.',
    )
    const kanban = within(alpha).getByTestId('tpl-update-alpha-kanban')
    expect(kanban).toHaveTextContent('Bloquée')
    expect(within(kanban).getByTestId('tpl-update-reason')).toHaveTextContent('type carte')
    expect(within(dialog).getByTestId('tpl-updates-ws-beta')).toBeInTheDocument()
    expect(api.post).not.toHaveBeenCalled()

    const confirm = within(dialog).getByTestId('tpl-updates-confirm')
    expect(confirm).toHaveTextContent('Mettre à jour 2 templates')
    fireEvent.click(confirm)

    await waitFor(() => expect(api.post).toHaveBeenCalledTimes(1))
    expect(api.post).toHaveBeenCalledWith('/me/template-updates/apply', {
      items: [
        { workspace: 'alpha', template: 'agile', from_version: 1, to_version: 3 },
        { workspace: 'beta', template: 'agile', from_version: 2, to_version: 3 },
      ],
    })
    expect(await within(dialog).findByTestId('tpl-updates-summary')).toHaveTextContent(
      'Mises à jour : 1 · ignorées : 1 · en échec : 0.',
    )
    expect(within(dialog).getByText('Bilan de la mise à jour')).toBeInTheDocument()
    expect(within(dialog).getByTestId('tpl-update-beta-agile')).toHaveTextContent(
      "changé depuis l'aperçu",
    )
    expect(within(dialog).queryByTestId('tpl-updates-confirm')).not.toBeInTheDocument()

    fireEvent.click(within(dialog).getByTestId('tpl-updates-close'))
    expect(screen.queryByTestId('tpl-updates-dialog')).not.toBeInTheDocument()
  })

  it('ne propose rien à confirmer quand tout est bloqué', async () => {
    route([PREVIEW[1]])
    renderButton()
    const dialog = await openDialog()
    await within(dialog).findByTestId('tpl-update-alpha-kanban')
    expect(within(dialog).getByTestId('tpl-updates-confirm')).toBeDisabled()
  })

  it("dit que tout est à jour quand l'aperçu ne trouve plus rien", async () => {
    route([])
    renderButton()
    const dialog = await openDialog()
    expect(await within(dialog).findByTestId('tpl-updates-none')).toBeInTheDocument()
    expect(within(dialog).getByTestId('tpl-updates-confirm')).toBeDisabled()
  })

  it("rend lisible une erreur de l'aperçu", async () => {
    route(new ApiError(500, 'analyse impossible', 'analyse impossible'))
    renderButton()
    const dialog = await openDialog()
    expect(await within(dialog).findByTestId('tpl-updates-error')).toHaveTextContent(
      'analyse impossible',
    )
    expect(within(dialog).getByTestId('tpl-updates-confirm')).toBeDisabled()
  })

  it('se ferme sur Échap sans rien envoyer', async () => {
    route(PREVIEW)
    renderButton()
    const dialog = await openDialog()
    await within(dialog).findByTestId('tpl-updates-ws-alpha')
    fireEvent.keyDown(document, { key: 'Escape' })
    expect(screen.queryByTestId('tpl-updates-dialog')).not.toBeInTheDocument()
    expect(api.post).not.toHaveBeenCalled()
  })
})
