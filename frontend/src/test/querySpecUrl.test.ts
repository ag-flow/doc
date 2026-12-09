import { describe, it, expect } from 'vitest'
import { readUrlState, writeUrlState } from '../lib/querySpecUrl'

describe('querySpecUrl', () => {
  it('aller-retour d’un tri multi-clé et de filtres', () => {
    const state = {
      spec: {
        filters: [
          { prop: 'statut', op: 'in' as const, values: ['en_cours', 'fait'] },
          { prop: 'poids', op: 'between' as const, values: ['3', '8'] },
          { prop: 'titre', op: 'contains' as const, value: 'socle' },
        ],
        sort: [
          { key: 'statut', dir: 'asc' as const },
          { key: 'title', dir: 'desc' as const },
        ],
        page: 3,
        type_slugs: null,
        content_types: null,
      },
      treeMode: false,
      listView: null,
    }
    const params = writeUrlState(state)
    expect(params.get('sort')).toBe('statut:asc,title:desc')
    expect(params.getAll('f')).toEqual([
      'statut:in:en_cours|fait',
      'poids:between:3|8',
      'titre:contains:socle',
    ])
    expect(readUrlState(params)).toEqual(state)
  })

  it('une URL vierge ne porte aucun paramètre', () => {
    const params = writeUrlState({
      spec: { filters: [], sort: [], page: 1, type_slugs: null, content_types: null },
      treeMode: true,
      listView: null,
    })
    expect([...params.keys()]).toEqual([])
  })

  it('aller-retour de la restriction de type', () => {
    // Un filtre qui ne survit ni au rechargement ni au partage du lien n'est
    // qu'à moitié posé.
    const state = {
      spec: { filters: [], sort: [], page: 1, type_slugs: ['epic', 'feature'], content_types: null },
      treeMode: true,
      listView: null,
    }
    const params = writeUrlState(state)
    expect(params.get('t')).toBe('epic|feature')
    expect(readUrlState(params)).toEqual(state)
  })

  it('valeurs contenant les séparateurs : échappées, jamais cassées', () => {
    const state = {
      spec: {
        filters: [{ prop: 'a:b', op: 'eq' as const, value: 'x|y,z~w' }],
        sort: [],
        page: 1,
        type_slugs: null,
        content_types: null,
      },
      treeMode: true,
      listView: null,
    }
    const round = readUrlState(writeUrlState(state))
    expect(round.spec.filters[0]).toEqual({ prop: 'a:b', op: 'eq', value: 'x|y,z~w' })
  })

  it('aller-retour de la restriction de type de CONTENU', () => {
    // Paramètre distinct de `t` : les deux axes se partagent indépendamment.
    const state = {
      spec: {
        filters: [], sort: [], page: 1,
        type_slugs: ['epic'],
        content_types: ['model-layout', 'table-schema'],
      },
      treeMode: true,
      listView: null,
    }
    const params = writeUrlState(state)
    expect(params.get('t')).toBe('epic')
    expect(params.get('ct')).toBe('model-layout|table-schema')
    expect(readUrlState(params)).toEqual(state)
  })

  it('paramètres illisibles ignorés (dégradation, pas de plantage)', () => {
    const params = new URLSearchParams('sort=&f=nimportequoi&f=statut:bidon:x&page=zero')
    expect(readUrlState(params)).toEqual({
      spec: { filters: [], sort: [], page: 1, type_slugs: null, content_types: null },
      treeMode: true,
      listView: null,
    })
  })

  it('vue de liste : aller-retour de son id dans `vl`', () => {
    const id = '0b7c4a52-6a43-4f2e-9d55-0c1d2b3a4f5e'
    const state = {
      spec: { filters: [], sort: [], page: 1, type_slugs: null, content_types: null },
      treeMode: true,
      listView: id,
    }
    const params = writeUrlState(state)
    expect(params.get('vl')).toBe(id)
    expect(readUrlState(params)).toEqual(state)
  })

  it('vue de liste : un id qui n’en a pas la forme est écarté', () => {
    for (const raw of ['../admin', 'abc', '0b7c4a52-6a43-4f2e-9d55-0c1d2b3a4f5e/rows']) {
      const params = new URLSearchParams({ vl: raw })
      expect(readUrlState(params).listView).toBeNull()
    }
  })
})
