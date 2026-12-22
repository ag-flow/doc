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
    // Aucun réglage retenu : la vue s'ouvre sans tag.
    prefsApi: { get: vi.fn(async () => ({ value: null })), set: vi.fn(async () => ({ value: null })) },
  }
})

import { listViewsApi, type ListViewFilter, type ListViewRows } from '../lib/api'
import { ListViewTable } from '../components/blocks/ListViewTable'
import { toggleListViewTag } from '../lib/listViewRows'

const FILTERS: ListViewFilter[] = [
  {
    index: 0,
    type_slug: 'lot',
    type_label: 'Lot',
    property: 'statut',
    label: 'Statut',
    values: [
      { slug: 'a_faire', label: 'À faire', color: null },
      { slug: 'fait', label: 'Fait', color: '#0a0' },
    ],
    active: [],
  },
  {
    index: 1,
    type_slug: 'tache',
    type_label: 'Tâche',
    property: 'statut',
    label: 'Statut',
    values: [{ slug: 'bloque', label: 'Bloqué', color: null }],
    active: [],
  },
]

function page(total: number, filters = FILTERS): ListViewRows {
  return {
    view_id: 'v1',
    name: 'Lots',
    columns: [],
    sort: 'title',
    dir: 'asc',
    page: 1,
    page_size: 50,
    total,
    has_next: false,
    filters,
    items: Array.from({ length: total }, (_, i) => ({
      id: `l${i}`,
      title: `Lot ${i}`,
      functional_type_slug: 'lot',
      type: 'md',
      updated_at: null,
      updated_by: null,
      properties: [],
      children: [],
    })),
  }
}

function renderTable() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(
    <QueryClientProvider client={qc}>
      <MemoryRouter>
        <ListViewTable ws="ws" block="blk" viewId="v1" types={[]} onReset={vi.fn()} />
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

function lastTags() {
  const calls = vi.mocked(listViewsApi.rows).mock.calls
  return calls[calls.length - 1][3].tags
}

beforeEach(() => {
  vi.clearAllMocks()
  vi.mocked(listViewsApi.rows).mockResolvedValue(page(2))
})

describe('Filtres en tête d’une vue de liste', () => {
  it('une rangée de tags par filtre, avec les valeurs de son type ; rien d’actif', async () => {
    renderTable()
    expect(await screen.findByTestId('lv-filter-0')).toHaveTextContent('Lot · Statut')
    expect(screen.getByTestId('lv-tag-0-fait')).toHaveAttribute('aria-pressed', 'false')
    expect(screen.getByTestId('lv-tag-1-bloque')).toBeInTheDocument()
    expect(screen.queryByTestId('lv-tag-1-fait')).not.toBeInTheDocument()
    expect(lastTags()).toEqual({})
  })

  it('cliquer des tags les envoie au serveur (OU dans un filtre), recliquer les retire', async () => {
    renderTable()
    fireEvent.click(await screen.findByTestId('lv-tag-0-fait'))
    await waitFor(() => expect(lastTags()).toEqual({ 0: ['fait'] }))
    fireEvent.click(screen.getByTestId('lv-tag-0-a_faire'))
    await waitFor(() => expect(lastTags()).toEqual({ 0: ['fait', 'a_faire'] }))
    expect(screen.getByTestId('lv-tag-0-fait')).toHaveAttribute('aria-pressed', 'true')
    fireEvent.click(screen.getByTestId('lv-tag-0-fait'))
    fireEvent.click(screen.getByTestId('lv-tag-0-a_faire'))
    await waitFor(() => expect(lastTags()).toEqual({}))
  })

  it('aucun résultat avec des tags actifs : les tags restent, un bouton les relâche', async () => {
    vi.mocked(listViewsApi.rows).mockImplementation(async (_w, _b, _v, q) =>
      page(Object.keys(q.tags ?? {}).length > 0 ? 0 : 2),
    )
    renderTable()
    fireEvent.click(await screen.findByTestId('lv-tag-1-bloque'))
    expect(await screen.findByTestId('list-view-empty')).toHaveTextContent('tags actifs')
    expect(screen.getByTestId('lv-filter-1')).toBeInTheDocument()
    fireEvent.click(screen.getByTestId('lv-clear-tags'))
    await waitFor(() => expect(lastTags()).toEqual({}))
  })

  it('une vue sans filtre n’affiche aucune rangée de tags', async () => {
    vi.mocked(listViewsApi.rows).mockResolvedValue(page(2, []))
    renderTable()
    await screen.findByTestId('list-view-table')
    expect(screen.queryByTestId('list-view-filters')).not.toBeInTheDocument()
  })
})

describe('toggleListViewTag', () => {
  it('active, cumule, puis retire le filtre vidé', () => {
    const a = toggleListViewTag({}, 0, 'x')
    expect(a).toEqual({ 0: ['x'] })
    const b = toggleListViewTag(a, 0, 'y')
    expect(b).toEqual({ 0: ['x', 'y'] })
    expect(toggleListViewTag(toggleListViewTag(b, 0, 'x'), 0, 'y')).toEqual({})
  })
})
