/**
 * Logique pure de l'affichage d'une vue de liste (épic Vues de liste, T2).
 *
 * Le serveur trie et imbrique : ici on ne fait que décider du tri demandé au
 * prochain clic d'en-tête et aplatir l'arbre reçu en lignes affichables, sans
 * jamais réordonner — un tri fait sur la seule page chargée serait faux.
 *
 * Les cases à cocher de l'action en masse (T4) ne portent que sur ce que la vue
 * a rendu : un objet masqué par un filtre n'est pas dans l'arbre reçu, il ne se
 * coche donc jamais par son parent.
 */

import type {
  ListViewActiveTags,
  ListViewColumn,
  ListViewItem,
  ListViewSortDir,
  PropertyValueBrief,
} from './api'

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

/** Ids de tous les objets rendus par la vue, à toute profondeur — un objet
 *  replié reste rendu : il est sous son parent, hors de l'écran par choix. */
export function listViewIds(items: ListViewItem[]): Set<string> {
  const ids = new Set<string>()
  const walk = (list: ListViewItem[]) => {
    for (const item of list) {
      ids.add(item.id)
      walk(item.children)
    }
  }
  walk(items)
  return ids
}

/** Cases cochées après un clic sur celle de `item` : elle se coche avec tous ses
 *  descendants rendus, ou se décoche avec eux. Cocher les enfants un à un ne
 *  coche jamais le parent. */
export function toggleListViewCheck(checked: ReadonlySet<string>, item: ListViewItem): Set<string> {
  const next = new Set(checked)
  const on = !checked.has(item.id)
  for (const id of listViewIds([item])) {
    if (on) next.add(id)
    else next.delete(id)
  }
  return next
}

/** Colonnes de tête (listes fermées : statut, priorité…) et colonnes de fin.
 *  Les premières s'affichent avant le titre, juste après le type : une valeur
 *  courte, qu'on lit d'un coup d'œil. Ordre de la vue gardé dans chaque groupe ;
 *  décidé sur le type de la propriété, jamais sur un slug. */
export function splitListViewColumns(columns: ListViewColumn[]): {
  lead: ListViewColumn[]
  rest: ListViewColumn[]
} {
  return {
    lead: columns.filter((c) => c.type === 'restricted_list'),
    rest: columns.filter((c) => c.type !== 'restricted_list'),
  }
}
