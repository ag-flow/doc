import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom'
import '../lib/i18n'

vi.mock('../lib/api', async () => {
  const actual = await vi.importActual<typeof import('../lib/api')>('../lib/api')
  return { ...actual, listViewsApi: { list: vi.fn(), create: vi.fn(), rows: vi.fn() } }
})

import { listViewsApi, type ListViewOut } from '../lib/api'
import { ListViewsPanel } from '../components/blocks/ListViewsPanel'

function view(id: string, title: string): ListViewOut {
  return { id, title, slug: null, updated_at: '' }
}

function Where() {
  return <span data-testid="where">{useLocation().pathname}</span>
}

function renderPanel(selected: string | null = null, onSelect = vi.fn()) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={['/ws/ws/blocs/blk/documents']}>
        <Routes>
          <Route
            path="*"
            element={
              <>
                <ListViewsPanel ws="ws" block="blk" selected={selected} onSelect={onSelect} />
                <Where />
              </>
            }
          />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  )
  return onSelect
}

beforeEach(() => {
  vi.clearAllMocks()
  vi.mocked(listViewsApi.list).mockResolvedValue([view('v1', 'Backlog par statut')])
})

describe('ListViewsPanel', () => {
  it('liste les vues de liste du bloc, avec la vue par défaut', async () => {
    renderPanel()
    await waitFor(() => expect(screen.getByTestId('open-list-view-v1')).toBeInTheDocument())
    expect(screen.getByText('Backlog par statut')).toBeInTheDocument()
    expect(screen.getByTestId('default-list-view-btn')).toHaveAttribute('aria-pressed', 'true')
  })

  it('sans vue, pas de « Vue par défaut » à choisir', async () => {
    vi.mocked(listViewsApi.list).mockResolvedValue([])
    renderPanel()
    await waitFor(() => expect(listViewsApi.list).toHaveBeenCalled())
    expect(screen.queryByTestId('default-list-view-btn')).not.toBeInTheDocument()
    expect(screen.getByTestId('new-list-view-btn')).toBeInTheDocument()
  })

  it('choisir une vue l’affiche (onSelect), sans ouvrir son document', async () => {
    const onSelect = renderPanel()
    fireEvent.click(await screen.findByTestId('open-list-view-v1'))
    expect(onSelect).toHaveBeenCalledWith('v1')
    expect(screen.getByTestId('where')).toHaveTextContent('/ws/ws/blocs/blk/documents')
  })

  it('vue choisie : « Vue par défaut » y revient, « Modifier la vue » ouvre le document', async () => {
    const onSelect = renderPanel('v1')
    expect(await screen.findByTestId('open-list-view-v1')).toHaveAttribute('aria-pressed', 'true')
    fireEvent.click(screen.getByTestId('default-list-view-btn'))
    expect(onSelect).toHaveBeenCalledWith(null)
    fireEvent.click(screen.getByTestId('edit-list-view-btn'))
    expect(screen.getByTestId('where')).toHaveTextContent('/ws/ws/blocs/blk/documents/v1')
  })

  it('crée une vue via listViewsApi.create (pas viewsApi) et ouvre son document', async () => {
    vi.mocked(listViewsApi.create).mockResolvedValue(view('v2', 'Nouvelle vue'))
    renderPanel()
    fireEvent.click(screen.getByTestId('new-list-view-btn'))
    await waitFor(() =>
      expect(listViewsApi.create).toHaveBeenCalledWith(
        'ws',
        'blk',
        expect.objectContaining({ title: 'Nouvelle vue' }),
      ),
    )
    await waitFor(() =>
      expect(screen.getByTestId('where')).toHaveTextContent('/ws/ws/blocs/blk/documents/v2'),
    )
  })
})
