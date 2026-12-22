import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router-dom'
import '../lib/i18n'

vi.mock('../lib/api', async () => {
  const actual = await vi.importActual<typeof import('../lib/api')>('../lib/api')
  return {
    ...actual,
    listViewsApi: { list: vi.fn(), create: vi.fn(), rows: vi.fn(), bulkSet: vi.fn() },
    // Aucun réglage retenu : la vue s'ouvre sans tag.
    prefsApi: { get: vi.fn(async () => ({ value: null })), set: vi.fn(async () => ({ value: null })) },
  }
})

import {
  ApiError,
  listViewsApi,
  type ListViewFilter,
  type ListViewItem,
  type ListViewRows,
} from '../lib/api'
import { ListViewTable } from '../components/blocks/ListViewTable'

const FILTERS: ListViewFilter[] = [
  {
    index: 0,
    type_slug: 'lot',
    type_label: 'Lot',
    property: 'statut',
    label: 'Statut',
    values: [{ slug: 'fait', label: 'Fait', color: null }],
    active: [],
  },
  {
    index: 1,
    type_slug: 'tache',
    type_label: 'Tâche',
    property: 'statut',
    label: 'Statut',
    values: [
      { slug: 'a_faire', label: 'À faire', color: null },
      { slug: 'fait', label: 'Fait', color: null },
    ],
    active: [],
  },
]

function item(id: string, type: string, children: ListViewItem[] = []): ListViewItem {
  return {
    id,
    title: id,
    functional_type_slug: type,
    type: 'md',
    updated_at: null,
    updated_by: null,
    properties: [],
    children,
  }
}

/** L1 > (T1, T2) et L2 > T3 ; avec le tag tâche « à faire » actif, T2 est masquée. */
function page(tags: Record<number, string[]> = {}, filters = FILTERS): ListViewRows {
  const hideT2 = (tags[1] ?? []).includes('a_faire')
  const l1 = item('L1', 'lot', hideT2 ? [item('T1', 'tache')] : [item('T1', 'tache'), item('T2', 'tache')])
  return {
    view_id: 'v1',
    name: 'Plan',
    columns: [],
    sort: 'title',
    dir: 'asc',
    page: 1,
    page_size: 50,
    total: 2,
    has_next: false,
    filters,
    items: [l1, item('L2', 'lot', [item('T3', 'tache')])],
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

const box = (id: string) => screen.getByTestId(`lv-check-${id}`) as HTMLInputElement
const button = () => screen.getByTestId('lv-bulk-btn')

function sent() {
  const calls = vi.mocked(listViewsApi.bulkSet).mock.calls
  return calls[calls.length - 1][3]
}

beforeEach(() => {
  vi.clearAllMocks()
  vi.mocked(listViewsApi.rows).mockImplementation(async (_w, _b, _v, q) => page(q.tags))
  vi.mocked(listViewsApi.bulkSet).mockResolvedValue({ changed: 2, unchanged: 1, skipped: 1, hidden: 0 })
})

describe('Action en masse d’une vue de liste — cases à cocher', () => {
  it('cocher un parent coche ses enfants affichés ; le décocher les décoche', async () => {
    renderTable()
    fireEvent.click(await screen.findByTestId('lv-check-L1'))
    expect([box('L1').checked, box('T1').checked, box('T2').checked]).toEqual([true, true, true])
    expect(box('L2').checked).toBe(false)
    expect(screen.getByTestId('lv-checked-count')).toHaveTextContent('3 cochés')
    fireEvent.click(box('L1'))
    expect([box('L1').checked, box('T1').checked, box('T2').checked]).toEqual([false, false, false])
  })

  it('cocher un à un tous les enfants ne coche pas le parent', async () => {
    renderTable()
    fireEvent.click(await screen.findByTestId('lv-check-T1'))
    fireEvent.click(box('T2'))
    expect(box('L1').checked).toBe(false)
  })

  it('avec un filtre actif, un enfant masqué n’est ni coché ni envoyé', async () => {
    renderTable()
    fireEvent.click(await screen.findByTestId('lv-tag-1-a_faire'))
    await waitFor(() => expect(screen.queryByTestId('lv-check-T2')).not.toBeInTheDocument())
    fireEvent.click(box('L1'))
    fireEvent.click(button())
    fireEvent.click(screen.getByTestId('lv-tag-1-fait'))
    await waitFor(() => expect(listViewsApi.bulkSet).toHaveBeenCalled())
    expect(sent().documentIds.sort()).toEqual(['L1', 'T1'])
    expect(sent().tags).toEqual({ 1: ['a_faire'] })
  })

  it('un objet coché puis masqué par un filtre n’est plus envoyé', async () => {
    renderTable()
    fireEvent.click(await screen.findByTestId('lv-check-T2'))
    fireEvent.click(box('T1'))
    fireEvent.click(screen.getByTestId('lv-tag-1-a_faire'))
    await waitFor(() => expect(screen.queryByTestId('lv-check-T2')).not.toBeInTheDocument())
    expect(screen.getByTestId('lv-checked-count')).toHaveTextContent('1 coché')
    fireEvent.click(button())
    fireEvent.click(screen.getByTestId('lv-tag-1-fait'))
    await waitFor(() => expect(listViewsApi.bulkSet).toHaveBeenCalled())
    expect(sent().documentIds).toEqual(['T1'])
  })

  it('une vue sans filtre n’a ni cases ni bouton', async () => {
    vi.mocked(listViewsApi.rows).mockResolvedValue(page({}, []))
    renderTable()
    await screen.findByTestId('lv-row-L1')
    expect(screen.queryByTestId('lv-check-L1')).not.toBeInTheDocument()
    expect(screen.queryByTestId('lv-bulk-btn')).not.toBeInTheDocument()
  })
})

describe('Action en masse d’une vue de liste — bouton et tags', () => {
  it('bouton relâché : un tag filtre, rien n’est modifié', async () => {
    renderTable()
    fireEvent.click(await screen.findByTestId('lv-check-T1'))
    expect(button()).toHaveAttribute('aria-pressed', 'false')
    fireEvent.click(screen.getByTestId('lv-tag-1-fait'))
    await waitFor(() => {
      const calls = vi.mocked(listViewsApi.rows).mock.calls
      expect(calls[calls.length - 1][3].tags).toEqual({ 1: ['fait'] })
    })
    expect(listViewsApi.bulkSet).not.toHaveBeenCalled()
  })

  it('bouton enfoncé : un tag ne filtre pas, il applique sa valeur en une opération', async () => {
    renderTable()
    fireEvent.click(await screen.findByTestId('lv-check-L1'))
    fireEvent.click(button())
    expect(button()).toHaveAttribute('aria-pressed', 'true')
    expect(screen.getByTestId('lv-tag-1-fait')).not.toHaveAttribute('aria-pressed')
    const rowsBefore = vi.mocked(listViewsApi.rows).mock.calls.length
    fireEvent.click(screen.getByTestId('lv-tag-1-fait'))
    await waitFor(() => expect(listViewsApi.bulkSet).toHaveBeenCalledTimes(1))
    expect(listViewsApi.bulkSet).toHaveBeenCalledWith('ws', 'blk', 'v1', {
      filterIndex: 1,
      value: 'fait',
      documentIds: expect.arrayContaining(['L1', 'T1', 'T2']) as string[],
      tags: {},
    })
    // Fin d'opération : bouton relâché, bilan affiché, vue relue (nouvelles valeurs).
    await waitFor(() => expect(button()).toHaveAttribute('aria-pressed', 'false'))
    expect(screen.getByTestId('lv-bulk-notice')).toHaveTextContent(
      '2 objets modifiés · 2 cochés laissés tels quels',
    )
    await waitFor(() => expect(vi.mocked(listViewsApi.rows).mock.calls.length).toBeGreaterThan(rowsBefore))
    // Le tag n'a pas filtré : la vue est relue sans tag actif.
    const calls = vi.mocked(listViewsApi.rows).mock.calls
    expect(calls[calls.length - 1][3].tags).toEqual({})
  })

  it('bouton enfoncé sans objet coché : rien n’est envoyé, un message le dit, le bouton se relâche', async () => {
    renderTable()
    await screen.findByTestId('lv-check-L1')
    fireEvent.click(button())
    fireEvent.click(screen.getByTestId('lv-tag-0-fait'))
    expect(listViewsApi.bulkSet).not.toHaveBeenCalled()
    expect(screen.getByTestId('lv-bulk-notice')).toHaveTextContent('Aucun objet coché')
    expect(button()).toHaveAttribute('aria-pressed', 'false')
  })

  it('aucun coché du type visé : le message le dit, le bouton se relâche', async () => {
    vi.mocked(listViewsApi.bulkSet).mockResolvedValue({ changed: 0, unchanged: 0, skipped: 1, hidden: 0 })
    renderTable()
    fireEvent.click(await screen.findByTestId('lv-check-T1'))
    fireEvent.click(button())
    fireEvent.click(screen.getByTestId('lv-tag-0-fait'))
    expect(await screen.findByTestId('lv-bulk-notice')).toHaveTextContent(
      "Aucun objet coché de type Lot : rien n'est modifié",
    )
    expect(button()).toHaveAttribute('aria-pressed', 'false')
  })

  it('un refus du serveur : rien n’est modifié, le message dit pourquoi, le bouton se relâche', async () => {
    vi.mocked(listViewsApi.bulkSet).mockRejectedValue(
      new ApiError(
        422,
        { detail: '« T1 » ne peut pas être modifié : contrainte ; rien n’est modifié' },
        '« T1 » ne peut pas être modifié : contrainte ; rien n’est modifié',
      ),
    )
    renderTable()
    fireEvent.click(await screen.findByTestId('lv-check-T1'))
    fireEvent.click(button())
    fireEvent.click(screen.getByTestId('lv-tag-1-fait'))
    const notice = await screen.findByTestId('lv-bulk-notice')
    expect(notice).toHaveAttribute('role', 'alert')
    expect(notice).toHaveTextContent('« T1 » ne peut pas être modifié')
    expect(button()).toHaveAttribute('aria-pressed', 'false')
  })

  it('les cases restent cochées après l’opération, et se décochent d’un geste', async () => {
    renderTable()
    fireEvent.click(await screen.findByTestId('lv-check-T1'))
    fireEvent.click(button())
    fireEvent.click(screen.getByTestId('lv-tag-1-fait'))
    await waitFor(() => expect(button()).toHaveAttribute('aria-pressed', 'false'))
    expect(box('T1').checked).toBe(true)
    fireEvent.click(screen.getByTestId('lv-uncheck-all'))
    expect(box('T1').checked).toBe(false)
  })
})
