import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import { Link, MemoryRouter, Route, Routes, useLocation } from 'react-router-dom'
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
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[url]}>
        <Routes>
          <Route
            path="/ws/:wsSlug/blocs/:blocSlug/documents"
            element={
              <>
                <BlockDocumentList />
                <Search />
                <Link to="/ws/ws/blocs/b1/documents" data-testid="vers-b1" />
                <Link to="/ws/autre/blocs/b1/documents" data-testid="vers-autre" />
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

describe('BlockDocumentList — copier la référence d’un ticket', () => {
  const writeText = vi.fn()
  beforeEach(() => {
    writeText.mockReset().mockResolvedValue(undefined)
    Object.assign(navigator, { clipboard: { writeText } })
  })

  it.each([
    ['vue de liste', `?vl=${VIEW_ID}`],
    ['table par défaut', ''],
  ])('%s : copie la référence sans ouvrir le ticket', async (_nom, search) => {
    vi.mocked(docsApi.getBlockTree).mockResolvedValue({
      block_slug: 'b1', page: 1, page_size: 25, total: 1, has_next: false,
      roots: [{ id: 'l1', title: 'Lot 1', functional_type_slug: 'lot', type: 'md', properties: [], children: [] }],
    } as never)
    renderList(`/ws/ws/blocs/b1/documents${search}`)
    fireEvent.click(await screen.findByTestId('copy-ref-l1'))
    expect(writeText).toHaveBeenCalledWith(
      `Lot 1 — ${window.location.origin}/ws/ws/blocs/b1/documents/l1`,
    )
    // Toujours sur la liste : la route du ticket n'existe pas ici, l'ouvrir viderait la page.
    expect(screen.getByTestId('copy-ref-l1')).toBeInTheDocument()
  })
})

describe('BlockDocumentList — dernière vue choisie', () => {
  const PREF = 'list-view-last:ws:b1'

  function retenue(value: unknown) {
    vi.mocked(prefsApi.get).mockImplementation(async (key) => ({
      key,
      value: (key === PREF ? value : null) as never,
    }))
  }

  it('choisir une vue la retient pour ce bloc ; « Vue par défaut » l’oublie', async () => {
    renderList()
    fireEvent.click(await screen.findByTestId(`open-list-view-${VIEW_ID}`))
    await waitFor(() => expect(prefsApi.set).toHaveBeenCalledWith(PREF, VIEW_ID))
    fireEvent.click(screen.getByTestId('default-list-view-btn'))
    await waitFor(() => expect(prefsApi.set).toHaveBeenCalledWith(PREF, null))
  })

  it('arrivée sans paramètre : la dernière vue se rouvre, sans charger la table par défaut', async () => {
    retenue(VIEW_ID)
    renderList()
    expect(await screen.findByTestId('lv-row-l1')).toBeInTheDocument()
    expect(docsApi.getBlockTree).not.toHaveBeenCalled()
    await waitFor(() => expect(screen.getByTestId('search')).toHaveTextContent(`vl=${VIEW_ID}`))
  })

  it('vue rouverte : « Vue par défaut » y revient quand même', async () => {
    retenue(VIEW_ID)
    renderList()
    await screen.findByTestId('lv-row-l1')
    fireEvent.click(screen.getByTestId('default-list-view-btn'))
    expect(await screen.findByTestId('docs-toolbar')).toBeInTheDocument()
    await waitFor(() => expect(screen.getByTestId('search')).not.toHaveTextContent('vl='))
  })

  it('l’URL prime : un lien avec un tri ouvre la table par défaut', async () => {
    retenue(VIEW_ID)
    renderList('/ws/ws/blocs/b1/documents?sort=title:desc')
    expect(await screen.findByTestId('docs-toolbar')).toBeInTheDocument()
    expect(listViewsApi.rows).not.toHaveBeenCalled()
  })

  it('vue supprimée depuis, ou préférence illisible : table par défaut', async () => {
    for (const value of ['11111111-6a43-4f2e-9d55-0c1d2b3a4f5e', { x: 1 }]) {
      retenue(value)
      const { unmount } = renderList()
      expect(await screen.findByTestId('docs-toolbar')).toBeInTheDocument()
      expect(listViewsApi.rows).not.toHaveBeenCalled()
      unmount()
    }
  })

  it('préférences injoignables : table par défaut', async () => {
    vi.mocked(prefsApi.get).mockRejectedValue(new Error('réseau'))
    renderList()
    expect(await screen.findByTestId('docs-toolbar')).toBeInTheDocument()
  })
})

describe('BlockDocumentList — aller sur un autre backlog et revenir', () => {
  const AUTRE = '22222222-6a43-4f2e-9d55-0c1d2b3a4f5e'
  const FILTRE = {
    index: 0, type_slug: 'lot', type_label: 'Lot', property: 'statut', label: 'Statut',
    values: [{ slug: 'fait', label: 'Fait', color: null }], active: [],
  }

  beforeEach(() => {
    const store = new Map<string, unknown>()
    vi.mocked(prefsApi.get).mockImplementation(async (key) => ({ key, value: (store.get(key) ?? null) as never }))
    vi.mocked(prefsApi.set).mockImplementation(async (key, value) => {
      store.set(key, value)
      return { key, value }
    })
    // Chaque workspace a ses propres vues, comme sur le serveur.
    vi.mocked(listViewsApi.list).mockImplementation(async (ws) => [
      { id: ws === 'ws' ? VIEW_ID : AUTRE, title: 'Backlog', slug: null, updated_at: '' },
    ])
    vi.mocked(listViewsApi.rows).mockResolvedValue({ ...ROWS, filters: [FILTRE] })
  })

  it('la vue et ses tags sont remis au retour ; l’autre backlog n’en hérite pas', async () => {
    renderList()
    fireEvent.click(await screen.findByTestId(`open-list-view-${VIEW_ID}`))
    fireEvent.click(await screen.findByTestId('lv-tag-0-fait'))
    await waitFor(() => expect(screen.getByTestId('lv-tag-0-fait')).toHaveAttribute('aria-pressed', 'true'))

    fireEvent.click(screen.getByTestId('vers-autre'))
    expect(await screen.findByTestId(`open-list-view-${AUTRE}`)).toHaveAttribute('aria-pressed', 'false')
    expect(await screen.findByTestId('docs-toolbar')).toBeInTheDocument()
    await waitFor(() => expect(screen.getByTestId('search')).toBeEmptyDOMElement())
    expect(listViewsApi.rows).not.toHaveBeenCalledWith('autre', 'b1', VIEW_ID, expect.anything())

    fireEvent.click(screen.getByTestId('vers-b1'))
    expect(await screen.findByTestId('lv-tag-0-fait')).toHaveAttribute('aria-pressed', 'true')
    await waitFor(() => expect(screen.getByTestId('search')).toHaveTextContent(`vl=${VIEW_ID}`))
  })
})
