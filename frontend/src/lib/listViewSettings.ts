/**
 * Réglages d'une vue de liste retenus d'une visite à l'autre : tags actifs et tri.
 *
 * La requête désigne un filtre par son RANG dans la vue, et le serveur refuse
 * (422) un tag qui n'existe plus. Enregistrer les rangs tels quels rendrait donc
 * la vue inutilisable, ou filtrerait le mauvais type, dès qu'on la modifie. On
 * enregistre le type et la propriété, et on relit le tout contre la vue actuelle :
 * ce qui n'existe plus est écarté, le reste est gardé.
 */

import type { ListViewActiveTags, ListViewColumn, ListViewFilter } from './api'
import { DEFAULT_LIST_VIEW_SORT, TITLE_SORT, type ListViewSort } from './listViewRows'

export interface ListViewSettings {
  sort: ListViewSort
  tags: ListViewActiveTags
}

interface SavedFilter {
  type: string
  property: string
  values: string[]
}

/** Forme enregistrée dans les préférences du compte. */
export interface SavedListViewSettings {
  sort: ListViewSort
  filters: SavedFilter[]
}

export const DEFAULT_LIST_VIEW_SETTINGS: ListViewSettings = { sort: DEFAULT_LIST_VIEW_SORT, tags: {} }

/** Réglages → forme enregistrée ; null s'ils sont ceux par défaut (rien à retenir). */
export function toSavedListViewSettings(
  { sort, tags }: ListViewSettings,
  filters: ListViewFilter[],
): SavedListViewSettings | null {
  // Un filtre sans tag actif s'enregistre aussi : deux filtres peuvent viser la
  // même propriété du même type, et seul leur ordre les distingue alors.
  const saved = filters.map((f) => ({
    type: f.type_slug,
    property: f.property,
    values: tags[f.index] ?? [],
  }))
  const isDefault =
    sort.key === DEFAULT_LIST_VIEW_SORT.key &&
    sort.dir === DEFAULT_LIST_VIEW_SORT.dir &&
    saved.every((f) => f.values.length === 0)
  return isDefault ? null : { sort, filters: saved }
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null
}

/** Forme enregistrée → réglages valables pour la vue telle qu'elle est aujourd'hui.
 *  Une préférence illisible donne les réglages par défaut. */
export function resolveListViewSettings(
  saved: unknown,
  filters: ListViewFilter[],
  columns: ListViewColumn[],
): ListViewSettings {
  if (!isRecord(saved)) return DEFAULT_LIST_VIEW_SETTINGS

  const remaining = Array.isArray(saved.filters) ? saved.filters.filter(isRecord) : []
  const tags: ListViewActiveTags = {}
  for (const f of filters) {
    const at = remaining.findIndex((s) => s.type === f.type_slug && s.property === f.property)
    if (at < 0) continue
    const [match] = remaining.splice(at, 1)
    const wanted: unknown[] = Array.isArray(match?.values) ? match.values : []
    const values = f.values.map((v) => v.slug).filter((slug) => wanted.includes(slug))
    if (values.length > 0) tags[f.index] = values
  }

  const { sort } = saved
  const known =
    isRecord(sort) && (sort.key === TITLE_SORT || columns.some((c) => c.slug === sort.key))
  return {
    sort: known
      ? { key: String(sort.key), dir: sort.dir === 'desc' ? 'desc' : 'asc' }
      : DEFAULT_LIST_VIEW_SORT,
    tags,
  }
}
