/**
 * Grille d'une vue de liste (épic Vues de liste, T2).
 *
 * Tout vient du serveur (`listViewsApi.rows`) : quels objets, dans quel ordre,
 * sous quel parent, avec quelles colonnes. On ne trie ni ne filtre ici — un tri
 * fait sur la seule page chargée serait faux. Le niveau 1 se charge par pages
 * (« Charger plus ») ; les niveaux suivants arrivent complets, dépliés.
 *
 * Les filtres de la vue (T3) s'affichent en tags au-dessus de la grille ; un tag
 * actif est envoyé au serveur, qui filtre. Tags actifs et tri sont retenus par
 * utilisateur et par vue, et remis à la visite suivante (`useListViewSettings`) :
 * les tags remis s'affichent actifs, on voit donc toujours ce qui filtre.
 *
 * Action en masse (T4) : chaque ligne a sa case ; bouton enfoncé, un clic sur un
 * tag applique sa valeur aux objets cochés de son type, en une opération serveur
 * (`useListViewBulk`). Sans filtre, pas de tag : ni bouton ni cases.
 *
 * Une vue devenue invalide (type ou propriété supprimé depuis) n'affiche pas
 * une grille vide : elle dit quoi corriger et propose de revenir à la vue par
 * défaut, ou d'ouvrir la vue pour la corriger.
 */

import { useMemo, useState } from 'react'
import { keepPreviousData, useInfiniteQuery, useQueryClient } from '@tanstack/react-query'
import { useNavigate } from 'react-router-dom'
import { useTranslation } from 'react-i18next'
import { ArrowDown, ArrowUp } from '@phosphor-icons/react'
import {
  ApiError,
  listViewsApi,
  type FunctionalTypeRich,
  type ListViewRows,
} from '../../lib/api'
import { formatApiError } from '../../lib/apiErrorText'
import {
  TITLE_SORT,
  nextListViewSort,
  splitListViewColumns,
  toggleListViewTag,
  visibleListViewLines,
} from '../../lib/listViewRows'
import { useListViewBulk } from '../../hooks/useListViewBulk'
import { useListViewSettings } from '../../hooks/useListViewSettings'
import { Button } from '../ui/button'
import { EmptyState, TableSkeleton } from '../ui/states'
import { ListViewBulkBar } from './ListViewBulkBar'
import { ListViewFilterBar } from './ListViewFilterBar'
import { ListViewRow, type ListViewTypeIndex } from './ListViewRow'

const PAGE_SIZE = 50

interface Props {
  ws: string
  block: string
  viewId: string
  /** Types du workspace : libellés et définitions (édition en place par type). */
  types: FunctionalTypeRich[]
  /** Revenir à la table par défaut du bloc. */
  onReset: () => void
}

export function ListViewTable({ ws, block, viewId, types, onReset }: Props) {
  const { t } = useTranslation()
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  const { sort, tags, ready, change } = useListViewSettings(ws, block, viewId)
  // Tout est déplié à l'arrivée : on ne retient que ce que l'utilisateur replie.
  const [collapsed, setCollapsed] = useState<ReadonlySet<string>>(new Set())

  const rows = useInfiniteQuery<ListViewRows>({
    queryKey: ['list-view-rows', ws, block, viewId, sort.key, sort.dir, tags],
    queryFn: ({ pageParam }) =>
      listViewsApi.rows(ws, block, viewId, {
        page: pageParam as number,
        pageSize: PAGE_SIZE,
        sort: sort.key,
        dir: sort.dir,
        tags,
      }),
    // Pas avant les réglages retenus : la vue s'afficherait d'abord sans filtre.
    enabled: ready,
    initialPageParam: 1,
    getNextPageParam: (last) => (last.has_next ? last.page + 1 : undefined),
    placeholderData: keepPreviousData,
  })

  const typeIndex = useMemo(() => {
    const m: ListViewTypeIndex = new Map()
    for (const ty of types) {
      m.set(ty.slug, {
        label: ty.label,
        props: new Map((ty.properties ?? []).map((p) => [p.slug, p])),
      })
    }
    return m
  }, [types])

  const pages = rows.data?.pages ?? []
  const first = pages[0]
  const items = useMemo(() => pages.flatMap((p) => p.items), [pages])
  const lines = useMemo(() => visibleListViewLines(items, collapsed), [items, collapsed])
  const bulk = useListViewBulk(ws, block, viewId, items, tags, onSaved)

  function openDoc(id: string) {
    void navigate(`/ws/${ws}/blocs/${block}/documents/${id}`)
  }

  function toggle(id: string) {
    setCollapsed((prev) => {
      const next = new Set(prev)
      if (next.has(id)) next.delete(id)
      else next.add(id)
      return next
    })
  }

  function onSaved() {
    // Une valeur modifiée (une ou en masse) peut déplacer la ligne : le serveur
    // retrie, et la vue montre la nouvelle valeur sans rechargement. La table
    // par défaut du bloc montre la même valeur : son cache est périmé aussi.
    void queryClient.invalidateQueries({ queryKey: ['list-view-rows', ws, block] })
    void queryClient.invalidateQueries({ queryKey: ['block-tree', ws, block] })
    void queryClient.invalidateQueries({ queryKey: ['block-query', ws, block] })
  }

  if (rows.isError) {
    return (
      <div className="dialog mb-4 gap-3 p-4" role="alert" data-testid="list-view-error">
        <p className="font-medium">{t('listViews.unusable')}</p>
        <p className="whitespace-pre-line text-[13px] text-ink/[0.7]" data-testid="list-view-error-detail">
          {formatApiError(rows.error, t)}
        </p>
        <div className="flex flex-wrap gap-2">
          <Button variant="secondary" onClick={onReset} data-testid="list-view-reset-btn">
            {t('listViews.backToDefault')}
          </Button>
          {/* Une vue supprimée (404) n'a plus de document à corriger. */}
          {!(rows.error instanceof ApiError && rows.error.status === 404) && (
            <Button variant="secondary" onClick={() => openDoc(viewId)} data-testid="list-view-fix-btn">
              {t('listViews.edit')}
            </Button>
          )}
        </div>
      </div>
    )
  }

  // `ready` aussi : au retour sur une vue, les lignes sans filtre de la visite
  // précédente sont encore en cache. Les montrer avant les réglages retenus ferait
  // croire à leur perte, et un clic à cet instant les écraserait.
  if (!ready || !first) return <TableSkeleton rows={8} columns={4} />

  // Les cases ne servent qu'à l'action en masse, qui passe par les tags.
  const { filters } = first
  const selectable = filters.length > 0
  // Type et listes fermées (statut…) avant le titre ; le reste après.
  const { lead, rest } = splitListViewColumns(first.columns)

  function onTag(index: number, slug: string) {
    const filter = filters.find((f) => f.index === index)
    if (bulk.pressed && filter) bulk.applyTag(filter, slug)
    else change((cur) => ({ tags: toggleListViewTag(cur.tags, index, slug) }), filters)
  }

  const header = (key: string, label: string) => {
    const active = sort.key === key ? sort.dir : null
    return (
      <th
        key={key}
        className="cursor-pointer select-none"
        aria-sort={active ? (active === 'asc' ? 'ascending' : 'descending') : undefined}
        onClick={() => change((cur) => ({ sort: nextListViewSort(cur.sort, key) }), filters)}
        data-testid={`lv-sort-${key}`}
      >
        <span className="inline-flex items-center gap-1">
          {label}
          {active && (
            <span className="inline-flex items-center text-accent" data-testid={`lv-sort-arrow-${key}`}>
              {active === 'asc' ? <ArrowUp size={12} weight="bold" /> : <ArrowDown size={12} weight="bold" />}
            </span>
          )}
        </span>
      </th>
    )
  }

  return (
    <div data-testid="list-view-table">
      {selectable && (
        <ListViewBulkBar
          pressed={bulk.pressed}
          pending={bulk.pending}
          checkedCount={bulk.checkedCount}
          notice={bulk.notice}
          onPress={bulk.press}
          onUncheckAll={bulk.uncheckAll}
        />
      )}
      {/* Au-dessus de l'état vide aussi : c'est là qu'on relâche un filtre. */}
      <ListViewFilterBar
        filters={filters}
        active={tags}
        applying={bulk.pressed}
        // Pendant la relecture qui suit un filtre, les lignes montrées sont les
        // anciennes : on n'applique rien sur une vue périmée.
        disabled={bulk.pending || (bulk.pressed && rows.isPlaceholderData)}
        onTag={onTag}
      />
      <div className="mb-4 text-[13px] text-ink/[0.55]" data-testid="list-view-count">
        {t('listViews.count', { count: first.total })}
      </div>
      {first.total === 0 ? (
        <EmptyState
          testId="list-view-empty"
          message={Object.keys(tags).length > 0 ? t('listViews.emptyFiltered') : t('listViews.empty')}
          action={
            Object.keys(tags).length > 0 ? (
              <Button variant="secondary" onClick={() => change(() => ({ tags: {} }), filters)} data-testid="lv-clear-tags">
                {t('listViews.clearTags')}
              </Button>
            ) : undefined
          }
        />
      ) : (
        <div className={`-mx-6 overflow-x-auto px-6 ${rows.isFetching ? 'opacity-60' : ''}`}>
          <table className="table">
            <thead>
              <tr>
                {selectable && <th className="w-8" aria-label={t('listViews.bulk.checkColumn')} />}
                <th>{t('listViews.typeColumn')}</th>
                {lead.map((c) => header(c.slug, c.label))}
                {header(TITLE_SORT, t('listViews.titleColumn'))}
                {rest.map((c) => header(c.slug, c.label))}
                <th />
              </tr>
            </thead>
            <tbody>
              {lines.map((line) => (
                <ListViewRow
                  key={line.item.id}
                  line={line}
                  ws={ws}
                  block={block}
                  columns={first.columns}
                  typeIndex={typeIndex}
                  isCollapsed={collapsed.has(line.item.id)}
                  selectable={selectable}
                  isChecked={bulk.checked.has(line.item.id)}
                  onCheck={bulk.toggle}
                  onToggle={toggle}
                  onOpen={openDoc}
                  onSaved={onSaved}
                />
              ))}
            </tbody>
          </table>
        </div>
      )}
      {rows.hasNextPage && (
        <div className="mt-3 flex justify-center">
          <Button
            variant="secondary"
            onClick={() => void rows.fetchNextPage()}
            disabled={rows.isFetchingNextPage}
            data-testid="list-view-load-more"
          >
            {rows.isFetchingNextPage ? t('common.loading') : t('listViews.loadMore')}
          </Button>
        </div>
      )}
    </div>
  )
}
