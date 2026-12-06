import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router-dom'

vi.mock('../lib/api', async () => {
  const actual = await vi.importActual<typeof import('../lib/api')>('../lib/api')
  return { ...actual, listViewsApi: { list: vi.fn(), create: vi.fn() } }
})

import { listViewsApi, type ListViewOut } from '../lib/api'
import { ListViewsPanel } from '../components/blocks/ListViewsPanel'

function view(id: string, title: string): ListViewOut {
  return { id, title, slug: null, updated_at: '' }
}

function renderPanel() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter>
        <ListViewsPanel ws="ws" block="blk" />
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

beforeEach(() => {
  vi.clearAllMocks()
  vi.mocked(listViewsApi.list).mockResolvedValue([view('v1', 'Backlog par statut')])
})

describe('ListViewsPanel', () => {
  it('liste les vues de liste du bloc', async () => {
    renderPanel()
    await waitFor(() => expect(screen.getByTestId('open-list-view-v1')).toBeInTheDocument())
    expect(screen.getByText('Backlog par statut')).toBeInTheDocument()
  })

  it('crée une vue via listViewsApi.create (pas viewsApi)', async () => {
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
  })
})
