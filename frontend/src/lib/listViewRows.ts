/**
 * Logique pure de l'affichage d'une vue de liste (épic Vues de liste, T2).
 *
 * Le serveur trie et imbrique : ici on ne fait que décider du tri demandé au
 * prochain clic d'en-tête et aplatir l'arbre reçu en lignes affichables, sans
 * jamais réordonner — un tri fait sur la seule page chargée serait faux.
 */

import type { ListViewActiveTags, ListViewItem, ListViewSortDir, PropertyValueBrief } from './api'

/** Clé de tri du titre ; toute autre clé est le slug d'une colonne de la vue. */
export const TITLE_SORT = 'title'

export interface ListViewSort {
  key: string
  dir: ListViewSortDir
}

/** Tri à l'ouverture d'une vue : par titre, croissant. */
export const DEFAULT_LIST_VIEW_SORT: ListViewSort = { key: TITLE_SORT, dir: 'asc' }

/** Tri après un clic sur l'en-tête `key` : une autre colonne part en croissant ;
 *  la même passe en décroissant, puis revient au tri par défaut. */
export function nextListViewSort(current: ListViewSort, key: string): ListViewSort {
  if (current.key !== key) return { key, dir: 'asc' }
  if (current.dir === 'asc') return { key, dir: 'desc' }
  return DEFAULT_LIST_VIEW_SORT
}

export interface ListViewLine {
  item: ListViewItem
  /** 0 pour le niveau 1. */
  depth: number
}

/** Lignes à afficher, dans l'ordre rendu par le serveur : chaque objet suivi de
 *  ses enfants, sauf s'il est replié. */
export function visibleListViewLines(
  items: ListViewItem[],
  collapsed: ReadonlySet<string>,
  depth = 0,
): ListViewLine[] {
  const lines: ListViewLine[] = []
  for (const item of items) {
    lines.push({ item, depth })
    if (!collapsed.has(item.id)) {
      lines.push(...visibleListViewLines(item.children, collapsed, depth + 1))
    }
  }
  return lines
}

/** Valeur de la colonne `slug` pour cet objet ; absente si son type ne la porte pas. */
export function listViewCell(item: ListViewItem, slug: string): PropertyValueBrief | undefined {
  return item.properties.find((p) => p.prop_slug === slug)
}

/** Tags actifs après un clic sur le tag `slug` du filtre `index` : il s'active,
 *  ou se désactive s'il l'était. Plusieurs tags d'un même filtre peuvent être
 *  actifs (OU). Un filtre sans tag actif disparaît de l'objet. */
export function toggleListViewTag(
  active: ListViewActiveTags,
  index: number,
  slug: string,
): ListViewActiveTags {
  const current = active[index] ?? []
  const next = current.includes(slug) ? current.filter((v) => v !== slug) : [...current, slug]
  const out: ListViewActiveTags = { ...active }
  if (next.length > 0) out[index] = next
  else delete out[index]
  return out
}
