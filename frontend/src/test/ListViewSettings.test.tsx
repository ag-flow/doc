import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router-dom'
import '../lib/i18n'

vi.mock('../lib/api', async () => {
  const actual = await vi.importActual<typeof import('../lib/api')>('../lib/api')
  return {
    ...actual,
    listViewsApi: { list: vi.fn(), create: vi.fn(), rows: vi.fn() },
    prefsApi: { get: vi.fn(), set: vi.fn() },
  }
})

import { ApiError, listViewsApi, prefsApi, type ListViewRows } from '../lib/api'
import { ListViewTable } from '../components/blocks/ListViewTable'

let valeurs: string[]
let store: Map<string, unknown>

/** Comme le serveur : un tag inconnu est refusé en 422. */
async function rows(_w: string, _b: string, viewId: string, q: Parameters<typeof listViewsApi.rows>[3]) {
  if ((q.tags?.[0] ?? []).some((v) => !valeurs.includes(v))) throw new ApiError(422, null, 'tag inconnu')
  return {
    view_id: viewId,
    name: 'Lots',
    columns: [{ slug: 'statut', label: 'Statut', type: 'restricted_list' }],
    sort: q.sort,
    dir: q.dir,
    page: 1,
    page_size: 50,
    total: 1,
    has_next: false,
    filters: [
      {
        index: 0,
        type_slug: 'lot',
        type_label: 'Lot',
        property: 'statut',
        label: 'Statut',
        values: valeurs.map((slug) => ({ slug, label: slug, color: null })),
        active: q.tags?.[0] ?? [],
      },
    ],
    items: [
      {
        id: 'l1', title: 'Lot 1', functional_type_slug: 'lot', type: 'md',
        updated_at: null, updated_by: null, properties: [], children: [],
      },
    ],
  } as ListViewRows
}

function newClient() {
  return new QueryClient({ defaultOptions: { queries: { retry: false } } })
}

function open(viewId = 'v1', qc = newClient()) {
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter>
        <ListViewTable ws="ws" block="blk" viewId={viewId} types={[]} onReset={vi.fn()} />
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

function pressed(testId: string) {
  return screen.getByTestId(testId).getAttribute('aria-pressed')
}

beforeEach(() => {
  vi.clearAllMocks()
  valeurs = ['a_faire', 'fait']
  store = new Map()
  vi.mocked(listViewsApi.rows).mockImplementation(rows)
  vi.mocked(prefsApi.get).mockImplementation(async (key) => ({ key, value: (store.get(key) ?? null) as never }))
  vi.mocked(prefsApi.set).mockImplementation(async (key, value) => {
    store.set(key, value)
    return { key, value }
  })
})

/** Clique un tag et un tri, attend l'enregistrement, quitte la page. */
async function regler(qc = newClient()) {
  const page = open('v1', qc)
  fireEvent.click(await screen.findByTestId('lv-tag-0-fait'))
  fireEvent.click(screen.getByTestId('lv-sort-statut'))
  await waitFor(() => expect(store.get('list-view:v1')).toMatchObject({ sort: { key: 'statut' } }))
  page.unmount()
}

describe('Vue de liste — réglages retenus d’une visite à l’autre', () => {
  it('rechargement : tags et tri de la dernière visite sont remis', async () => {
    await regler()
    open()
    expect(await screen.findByTestId('lv-tag-0-fait')).toHaveAttribute('aria-pressed', 'true')
    expect(pressed('lv-tag-0-a_faire')).toBe('false')
    expect(screen.getByTestId('lv-sort-arrow-statut')).toBeInTheDocument()
  })

  it('retour immédiat, enregistrement encore en vol : le dernier réglage gagne', async () => {
    const qc = newClient()
    vi.mocked(prefsApi.set).mockImplementation(() => new Promise(() => {}))
    const page = open('v1', qc)
    fireEvent.click(await screen.findByTestId('lv-tag-0-fait'))
    page.unmount()
    open('v1', qc)
    expect(await screen.findByTestId('lv-tag-0-fait')).toHaveAttribute('aria-pressed', 'true')
  })

  it('chaque vue a ses réglages', async () => {
    await regler()
    open('v2')
    expect(await screen.findByTestId('lv-tag-0-fait')).toHaveAttribute('aria-pressed', 'false')
  })

  it('tout relâcher efface la préférence', async () => {
    const page = open()
    fireEvent.click(await screen.findByTestId('lv-tag-0-fait'))
    await waitFor(() => expect(store.get('list-view:v1')).toBeTruthy())
    fireEvent.click(screen.getByTestId('lv-tag-0-fait'))
    await waitFor(() => expect(store.get('list-view:v1')).toBeNull())
    page.unmount()
  })

  it('valeur supprimée depuis : la vue s’ouvre sans elle, au lieu d’un refus', async () => {
    const qc = newClient()
    await regler(qc)
    valeurs = ['a_faire']
    open('v1', qc)
    expect(await screen.findByTestId('lv-tag-0-a_faire')).toBeInTheDocument()
    expect(screen.queryByTestId('list-view-error')).not.toBeInTheDocument()
  })

  it('préférences injoignables : la vue s’ouvre avec les réglages par défaut', async () => {
    vi.mocked(prefsApi.get).mockRejectedValue(new Error('réseau'))
    open()
    expect(await screen.findByTestId('lv-row-l1')).toBeInTheDocument()
    expect(pressed('lv-tag-0-fait')).toBe('false')
  })
})
