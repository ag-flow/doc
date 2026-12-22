import { describe, it, expect } from 'vitest'
import type { ListViewColumn, ListViewFilter } from '../lib/api'
import { resolveListViewSettings, toSavedListViewSettings } from '../lib/listViewSettings'

function filter(index: number, type_slug: string, slugs: string[]): ListViewFilter {
  return {
    index,
    type_slug,
    type_label: type_slug,
    property: 'statut',
    label: 'Statut',
    values: slugs.map((slug) => ({ slug, label: slug, color: null })),
    active: [],
  }
}

const COLUMNS: ListViewColumn[] = [{ slug: 'statut', label: 'Statut', type: 'restricted_list' }]
const LOT = filter(0, 'lot', ['a_faire', 'fait'])
const TACHE = filter(1, 'tache', ['bloque'])
const TITLE = { key: 'title', dir: 'asc' } as const

describe('Réglages mémorisés d’une vue de liste', () => {
  it('aller-retour : tags et tri reviennent à l’identique', () => {
    const settings = { sort: { key: 'statut', dir: 'desc' as const }, tags: { 0: ['fait'], 1: ['bloque'] } }
    const saved = toSavedListViewSettings(settings, [LOT, TACHE])
    expect(resolveListViewSettings(saved, [LOT, TACHE], COLUMNS)).toEqual(settings)
  })

  it('réglages par défaut : rien à enregistrer', () => {
    expect(toSavedListViewSettings({ sort: TITLE, tags: {} }, [LOT])).toBeNull()
  })

  it('filtres réordonnés dans la vue : les tags suivent leur type, pas leur rang', () => {
    const saved = toSavedListViewSettings({ sort: TITLE, tags: { 0: ['fait'] } }, [LOT, TACHE])
    const moved = [{ ...TACHE, index: 0 }, { ...LOT, index: 1 }]
    expect(resolveListViewSettings(saved, moved, COLUMNS).tags).toEqual({ 1: ['fait'] })
  })

  it('valeur, filtre ou colonne disparus : écartés, le reste est gardé', () => {
    const saved = toSavedListViewSettings(
      { sort: { key: 'statut', dir: 'desc' }, tags: { 0: ['a_faire', 'fait'], 1: ['bloque'] } },
      [LOT, TACHE],
    )
    expect(resolveListViewSettings(saved, [filter(0, 'lot', ['fait'])], [])).toEqual({
      sort: TITLE,
      tags: { 0: ['fait'] },
    })
  })

  it('deux filtres sur la même propriété du même type gardent chacun leurs tags', () => {
    const twins = [LOT, { ...LOT, index: 1 }]
    const settings = { sort: TITLE, tags: { 1: ['fait'] } }
    expect(resolveListViewSettings(toSavedListViewSettings(settings, twins), twins, COLUMNS)).toEqual(settings)
  })

  it('préférence illisible : réglages par défaut', () => {
    for (const bad of [null, 3, 'x', [], { filters: 'x', sort: 1 }, { filters: [null, { values: 2 }] }]) {
      expect(resolveListViewSettings(bad, [LOT], COLUMNS)).toEqual({ sort: TITLE, tags: {} })
    }
  })
})
