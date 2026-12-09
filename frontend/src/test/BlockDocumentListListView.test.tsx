import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import '../lib/i18n'

vi.mock('../lib/api', async () => {
  const actual = await vi.importActual<typeof import('../lib/api')>('../lib/api')
  return {
    ...actual,
    docsApi: {
      ...actual.docsApi,
      getBlocks: vi.fn(),
      getBlockDocuments: vi.fn(),
      getPresentTypeSlugs: vi.fn(),
      getPresentContentTypes: vi.fn(),
      getTypesRich: vi.fn(),
      getBlockTree: vi.fn(),
      getAllowedTypes: vi.fn(),
    },
    viewsApi: { list: vi.fn(), create: vi.fn(), remove: vi.fn() },
    prefsApi: { get: vi.fn(), set: vi.fn() },
    listViewsApi: { list: vi.fn(), create: vi.fn(), rows: vi.fn() },
  }
})

import { docsApi, listViewsApi, prefsApi, viewsApi, type ListViewRows } from '../lib/api'
import { BlockDocumentList } from '../pages/BlockDocumentList'

const VIEW_ID = '0b7c4a52-6a43-4f2e-9d55-0c1d2b3a4f5e'

const ROWS: ListViewRows = {
  view_id: VIEW_ID,
  name: 'Lots',
  columns: [],
  sort: 'title',
  dir: 'asc',
  page: 1,
  page_size: 50,
  total: 1,
  has_next: false,
  filters: [],
  items: [
    {
      id: 'l1',
      title: 'Lot 1',
      functional_type_slug: 'lot',
      type: 'md',
      updated_at: null,
      updated_by: null,
      properties: [],
      children: [],
    },
  ],
}

function Search() {
  return <span data-testid="search">{useLocation().search}</span>
}

function renderList(url = '/ws/ws/blocs/b1/documents') {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[url]}>
        <Routes>
          <Route
            path="/ws/:wsSlug/blocs/:blocSlug/documents"
            element={
              <>
                <BlockDocumentList />
                <Search />
              </>
            }
          />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

beforeEach(() => {
  vi.clearAllMocks()
  vi.mocked(docsApi.getBlocks).mockResolvedValue([])
  vi.mocked(docsApi.getBlockDocuments).mockResolvedValue([])
  vi.mocked(docsApi.getPresentTypeSlugs).mockResolvedValue([])
  vi.mocked(docsApi.getPresentContentTypes).mockResolvedValue([])
  vi.mocked(docsApi.getTypesRich).mockResolvedValue([])
  vi.mocked(docsApi.getAllowedTypes).mockResolvedValue([])
  vi.mocked(docsApi.getBlockTree).mockResolvedValue({
    block_slug: 'b1', page: 1, page_size: 25, total: 0, has_next: false, roots: [],
  })
  vi.mocked(viewsApi.list).mockResolvedValue([])
  vi.mocked(prefsApi.get).mockResolvedValue({ key: 'k', value: null })
  vi.mocked(prefsApi.set).mockResolvedValue({ key: 'k', value: null })
  vi.mocked(listViewsApi.list).mockResolvedValue([
    { id: VIEW_ID, title: 'Lots', slug: null, updated_at: '' },
  ])
  vi.mocked(listViewsApi.rows).mockResolvedValue(ROWS)
})

describe('BlockDocumentList — vue de liste', () => {
  it('`vl` dans l’URL : la vue remplace la table par défaut et ses réglages', async () => {
    renderList(`/ws/ws/blocs/b1/documents?vl=${VIEW_ID}`)
    expect(await screen.findByTestId('lv-row-l1')).toBeInTheDocument()
    expect(listViewsApi.rows).toHaveBeenCalledWith('ws', 'b1', VIEW_ID, expect.anything())
    expect(screen.queryByTestId('documents-empty')).not.toBeInTheDocument()
    expect(screen.queryByTestId('docs-toolbar')).not.toBeInTheDocument()
    expect(screen.queryByTestId('columns-btn')).not.toBeInTheDocument()
    expect(screen.queryByTestId('toggle-view-btn')).not.toBeInTheDocument()
  })

  it('choisir une vue l’affiche et l’écrit dans l’URL ; « Vue par défaut » revient', async () => {
    renderList()
    fireEvent.click(await screen.findByTestId(`open-list-view-${VIEW_ID}`))
    expect(await screen.findByTestId('list-view-table')).toBeInTheDocument()
    await waitFor(() => expect(screen.getByTestId('search')).toHaveTextContent(`vl=${VIEW_ID}`))

    fireEvent.click(screen.getByTestId('default-list-view-btn'))
    expect(await screen.findByTestId('docs-toolbar')).toBeInTheDocument()
    expect(screen.queryByTestId('list-view-table')).not.toBeInTheDocument()
    await waitFor(() => expect(screen.getByTestId('search')).not.toHaveTextContent('vl='))
  })
})
