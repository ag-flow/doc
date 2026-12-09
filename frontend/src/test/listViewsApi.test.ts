import { describe, it, expect, vi } from 'vitest'
import { api, listViewsApi } from '../lib/api'

describe('listViewsApi.rows', () => {
  it('envoie tri, page et un `f=<rang>:<valeurs>` par filtre actif', async () => {
    const get = vi.spyOn(api, 'get').mockResolvedValue({})
    await listViewsApi.rows('ws', 'blk', 'v1', {
      page: 2,
      pageSize: 50,
      sort: 'statut',
      dir: 'desc',
      tags: { 0: ['a_faire', 'fait'], 1: [], 2: ['bloque'] },
    })
    const url = new URL(String(get.mock.calls[0][0]), 'http://x')
    expect(url.pathname).toBe('/workspaces/ws/blocks/blk/list-views/v1/rows')
    expect(url.searchParams.get('page')).toBe('2')
    expect(url.searchParams.get('dir')).toBe('desc')
    // Un filtre vide n'est pas envoyé : il ne réduit rien.
    expect(url.searchParams.getAll('f')).toEqual(['0:a_faire,fait', '2:bloque'])
  })
})

describe('listViewsApi.bulkSet', () => {
  it('poste le tag cliqué, les objets cochés et les tags actifs au format du rendu', async () => {
    const post = vi.spyOn(api, 'post').mockResolvedValue({})
    await listViewsApi.bulkSet('ws', 'blk', 'v1', {
      filterIndex: 1,
      value: 'fait',
      documentIds: ['a', 'b'],
      tags: { 0: ['a_faire'], 1: [] },
    })
    expect(post).toHaveBeenCalledWith('/workspaces/ws/blocks/blk/list-views/v1/bulk-set', {
      filter_index: 1,
      value: 'fait',
      document_ids: ['a', 'b'],
      filters: ['0:a_faire'],
    })
  })
})
