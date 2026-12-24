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

import {
  ApiError,
  listViewsApi,
  type FunctionalTypeRich,
  type ListViewItem,
  type ListViewRows,
} from '../lib/api'
import { ListViewTable } from '../components/blocks/ListViewTable'

const STATUTS = [
  { id: 'av1', slug: 'a_faire', label: 'À faire', position: 0, color: null },
  { id: 'av2', slug: 'fait', label: 'Fait', position: 1, color: null },
]

function type(slug: string, label: string, props: string[]): FunctionalTypeRich {
  return {
    slug,
    label,
    properties: props.map((p) => ({
      slug: p,
      label: p,
      type: 'restricted_list',
      default_value: null,
      required: false,
      behavior: null,
      allowed_values: STATUTS,
    })),
  } as unknown as FunctionalTypeRich
}

const TYPES = [type('lot', 'Lot', ['statut']), type('tache', 'Tâche', ['statut']), type('note', 'Note', [])]

function item(id: string, ty: string, statut: string | null, children: ListViewItem[] = []): ListViewItem {
  return {
    id,
    title: id,
    functional_type_slug: ty,
    type: 'md',
    updated_at: null,
    updated_by: null,
    properties: statut
      ? [{ prop_slug: 'statut', type: 'restricted_list', value: null, allowed_value_slug: statut, allowed_value_label: statut }]
      : [],
    children,
  }
}

function page(items: ListViewItem[], extra: Partial<ListViewRows> = {}): ListViewRows {
  return {
    view_id: 'v1',
    name: 'Lots',
    columns: [{ slug: 'statut', label: 'Statut', type: 'restricted_list' }],
    sort: 'title',
    dir: 'asc',
    page: 1,
    page_size: 50,
    total: items.length,
    has_next: false,
    items,
    filters: [],
    ...extra,
  }
}

const TREE = [
  item('L-A1', 'lot', 'a_faire', [item('T-x', 'tache', 'fait'), item('N-1', 'note', null)]),
  item('L-B1', 'lot', null),
]

function renderTable(onReset = vi.fn()) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(
    <QueryClientProvider client={qc}>
      <MemoryRouter>
        <ListViewTable ws="ws" block="blk" viewId="v1" types={TYPES} onReset={onReset} />
      </MemoryRouter>
    </QueryClientProvider>,
  )
  return onReset
}

beforeEach(() => {
  vi.clearAllMocks()
  vi.mocked(listViewsApi.rows).mockResolvedValue(page(TREE))
})

describe('ListViewTable', () => {
  it('affiche les niveaux imbriqués, dépliés, avec les colonnes rendues par le serveur', async () => {
    renderTable()
    expect(await screen.findByTestId('lv-row-L-A1')).toBeInTheDocument()
    expect(screen.getByTestId('lv-row-T-x')).toBeInTheDocument()
    expect(screen.getByTestId('lv-sort-statut')).toHaveTextContent('Statut')
    expect(screen.getByTestId('lv-row-T-x')).toHaveTextContent('Tâche')
    expect(screen.getByTestId('list-view-count')).toHaveTextContent('2 objets')
    expect(listViewsApi.rows).toHaveBeenCalledWith('ws', 'blk', 'v1', {
      page: 1, pageSize: 50, sort: 'title', dir: 'asc', tags: {},
    })
  })

  it('type et listes fermées avant le titre, les autres colonnes après', async () => {
    vi.mocked(listViewsApi.rows).mockResolvedValue(
      page(TREE, {
        columns: [
          { slug: 'echeance', label: 'Échéance', type: 'date' },
          { slug: 'statut', label: 'Statut', type: 'restricted_list' },
        ],
      }),
    )
    renderTable()
    await screen.findByTestId('lv-row-L-A1')
    const heads = screen.getAllByRole('columnheader').map((th) => th.textContent)
    expect(heads).toEqual(['Type', 'Statut', 'Titre', 'Échéance', ''])
    const cells = Array.from(screen.getByTestId('lv-row-T-x').children).map((td) => td.getAttribute('data-testid'))
    expect(cells.slice(1, 3)).toEqual(['lv-cell-T-x-statut', null])
    expect(cells[3]).toBe('lv-cell-T-x-echeance')
  })

  it('une colonne que le type ne porte pas reste vide', async () => {
    renderTable()
    expect(await screen.findByTestId('lv-cell-N-1-statut')).toBeEmptyDOMElement()
    expect(screen.getByTestId('lv-cell-T-x-statut')).toHaveTextContent('Fait')
  })

  it('replier un parent masque ses enfants', async () => {
    renderTable()
    fireEvent.click(await screen.findByTestId('lv-toggle-L-A1'))
    expect(screen.queryByTestId('lv-row-T-x')).not.toBeInTheDocument()
    fireEvent.click(screen.getByTestId('lv-toggle-L-A1'))
    expect(screen.getByTestId('lv-row-T-x')).toBeInTheDocument()
  })

  it('trier redemande au serveur : croissant, décroissant, puis tri par défaut', async () => {
    renderTable()
    fireEvent.click(await screen.findByTestId('lv-sort-statut'))
    await waitFor(() =>
      expect(listViewsApi.rows).toHaveBeenLastCalledWith('ws', 'blk', 'v1', {
        page: 1, pageSize: 50, sort: 'statut', dir: 'asc', tags: {},
      }),
    )
    fireEvent.click(screen.getByTestId('lv-sort-statut'))
    await waitFor(() =>
      expect(listViewsApi.rows).toHaveBeenLastCalledWith('ws', 'blk', 'v1', {
        page: 1, pageSize: 50, sort: 'statut', dir: 'desc', tags: {},
      }),
    )
    expect(screen.getByTestId('lv-sort-statut')).toHaveAttribute('aria-sort', 'descending')
  })

  it('« Charger plus » demande la page suivante du niveau 1', async () => {
    vi.mocked(listViewsApi.rows).mockImplementation(async (_ws, _b, _v, q) =>
      q.page === 1
        ? page([TREE[0]], { total: 2, has_next: true })
        : page([TREE[1]], { page: 2, total: 2, has_next: false }),
    )
    renderTable()
    fireEvent.click(await screen.findByTestId('list-view-load-more'))
    expect(await screen.findByTestId('lv-row-L-B1')).toBeInTheDocument()
    expect(screen.getByTestId('lv-row-L-A1')).toBeInTheDocument()
    expect(screen.queryByTestId('list-view-load-more')).not.toBeInTheDocument()
  })

  it('vue vide : un message, pas une grille blanche', async () => {
    vi.mocked(listViewsApi.rows).mockResolvedValue(page([]))
    renderTable()
    expect(await screen.findByTestId('list-view-empty')).toBeInTheDocument()
  })

  it('vue invalide : dit quoi corriger et propose la vue par défaut', async () => {
    const detail = {
      code: 'list_view_invalid',
      message: 'vue de liste invalide (1 erreur(s))',
      issues: [{ path: 'columns.lot', code: 'unknown_property', message: "propriété inconnue : 'statut'" }],
    }
    vi.mocked(listViewsApi.rows).mockRejectedValue(new ApiError(422, detail, detail.message))
    const onReset = renderTable()
    const text = await screen.findByTestId('list-view-error-detail')
    expect(text).toHaveTextContent("columns.lot : propriété inconnue : 'statut'")
    fireEvent.click(screen.getByTestId('list-view-reset-btn'))
    expect(onReset).toHaveBeenCalled()
  })
})
