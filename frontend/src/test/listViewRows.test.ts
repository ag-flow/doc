import { describe, it, expect } from 'vitest'
import type { ListViewItem } from '../lib/api'
import {
  DEFAULT_LIST_VIEW_SORT,
  listViewCell,
  listViewIds,
  nextListViewSort,
  splitListViewColumns,
  toggleListViewCheck,
  visibleListViewLines,
} from '../lib/listViewRows'

function item(id: string, children: ListViewItem[] = []): ListViewItem {
  return {
    id,
    title: id,
    functional_type_slug: 'lot',
    type: 'md',
    updated_at: null,
    updated_by: null,
    properties: [],
    children,
  }
}

describe('nextListViewSort', () => {
  it('une autre colonne part en croissant', () => {
    expect(nextListViewSort(DEFAULT_LIST_VIEW_SORT, 'statut')).toEqual({ key: 'statut', dir: 'asc' })
  })

  it('la même colonne : croissant → décroissant → tri par défaut', () => {
    const desc = nextListViewSort({ key: 'statut', dir: 'asc' }, 'statut')
    expect(desc).toEqual({ key: 'statut', dir: 'desc' })
    expect(nextListViewSort(desc, 'statut')).toEqual(DEFAULT_LIST_VIEW_SORT)
  })

  it('le titre bascule entre croissant et décroissant', () => {
    const desc = nextListViewSort(DEFAULT_LIST_VIEW_SORT, 'title')
    expect(desc).toEqual({ key: 'title', dir: 'desc' })
    expect(nextListViewSort(desc, 'title')).toEqual(DEFAULT_LIST_VIEW_SORT)
  })
})

describe('visibleListViewLines', () => {
  const tree = [item('a', [item('a1', [item('a1x')]), item('a2')]), item('b')]

  it('tout déplié : chaque enfant sous son parent, dans l’ordre reçu', () => {
    const lines = visibleListViewLines(tree, new Set())
    expect(lines.map((l) => [l.item.id, l.depth])).toEqual([
      ['a', 0], ['a1', 1], ['a1x', 2], ['a2', 1], ['b', 0],
    ])
  })

  it('un parent replié masque toute sa descendance', () => {
    const lines = visibleListViewLines(tree, new Set(['a1']))
    expect(lines.map((l) => l.item.id)).toEqual(['a', 'a1', 'a2', 'b'])
  })
})

describe('listViewCell', () => {
  it('rend la valeur de la colonne, ou rien si le type ne la porte pas', () => {
    const it1 = item('x')
    it1.properties = [
      { prop_slug: 'statut', type: 'restricted_list', value: null, allowed_value_slug: 'fait', allowed_value_label: 'Fait' },
    ]
    expect(listViewCell(it1, 'statut')?.allowed_value_slug).toBe('fait')
    expect(listViewCell(it1, 'echeance')).toBeUndefined()
  })
})

describe('cases de l’action en masse', () => {
  const tree = [item('L1', [item('T1', [item('S1')]), item('T2')]), item('L2')]

  it('listViewIds rend tous les objets reçus, à toute profondeur', () => {
    expect([...listViewIds(tree)].sort()).toEqual(['L1', 'L2', 'S1', 'T1', 'T2'])
  })

  it('cocher un parent coche ses descendants ; le décocher les décoche', () => {
    const on = toggleListViewCheck(new Set(['L2']), tree[0])
    expect([...on].sort()).toEqual(['L1', 'L2', 'S1', 'T1', 'T2'])
    expect([...toggleListViewCheck(on, tree[0])]).toEqual(['L2'])
  })

  it('cocher tous les enfants un à un ne coche pas le parent', () => {
    const [t1, t2] = tree[0].children
    const both = toggleListViewCheck(toggleListViewCheck(new Set(), t1), t2)
    expect(both.has('L1')).toBe(false)
  })
})

describe('splitListViewColumns', () => {
  it('met les listes fermées en tête, sans changer l’ordre de la vue dans chaque groupe', () => {
    const cols = [
      { slug: 'echeance', label: 'Échéance', type: 'date' },
      { slug: 'statut', label: 'Statut', type: 'restricted_list' },
      { slug: 'estimation', label: 'Estimation', type: 'int' },
      { slug: 'priorite', label: 'Priorité', type: 'restricted_list' },
    ]
    const { lead, rest } = splitListViewColumns(cols)
    expect(lead.map((c) => c.slug)).toEqual(['statut', 'priorite'])
    expect(rest.map((c) => c.slug)).toEqual(['echeance', 'estimation'])
  })
})
