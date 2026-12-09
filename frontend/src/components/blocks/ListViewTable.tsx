/**
 * Grille d'une vue de liste (épic Vues de liste, T2).
 *
 * Tout vient du serveur (`listViewsApi.rows`) : quels objets, dans quel ordre,
 * sous quel parent, avec quelles colonnes. On ne trie ni ne filtre ici — un tri
 * fait sur la seule page chargée serait faux. Le niveau 1 se charge par pages
 * (« Charger plus ») ; les niveaux suivants arrivent complets, dépliés.
 *
 * Une vue devenue invalide (type ou propriété supprimé depuis) n'affiche pas
 * une grille vide : elle dit quoi corriger et propose de revenir à la vue par
 * défaut, ou d'ouvrir la vue pour la corriger.
 */

import { useMemo, useState } from 'react'
import { keepPreviousData, useInfiniteQuery, useQueryClient } from '@tanstack/react-query'
import { useNavigate } from 'react-router-dom'
import { useTranslation } from 'react-i18next'
import { ArrowDown, ArrowSquareOut, ArrowUp } from '@phosphor-icons/react'
import {
  ApiError,
  listViewsApi,
  type FunctionalTypeRich,
  type ListViewColumn,
  type ListViewRows,
  type PropertyDefRich,
} from '../../lib/api'
import { formatApiError } from '../../lib/apiErrorText'
import {
  DEFAULT_LIST_VIEW_SORT,
  TITLE_SORT,
  listViewCell,
  nextListViewSort,
  visibleListViewLines,
  type ListViewLine,
  type ListViewSort,
} from '../../lib/listViewRows'
import { Button } from '../ui/button'
import { EmptyState, TableSkeleton } from '../ui/states'
import { InlinePropertyCell } from '../InlinePropertyCell'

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
  const [sort, setSort] = useState<ListViewSort>(DEFAULT_LIST_VIEW_SORT)
  // Tout est déplié à l'arrivée : on ne retient que ce que l'utilisateur replie.
  const [collapsed, setCollapsed] = useState<ReadonlySet<string>>(new Set())

  const rows = useInfiniteQuery<ListViewRows>({
    queryKey: ['list-view-rows', ws, block, viewId, sort.key, sort.dir],
    queryFn: ({ pageParam }) =>
      listViewsApi.rows(ws, block, viewId, {
        page: pageParam as number,
        pageSize: PAGE_SIZE,
        sort: sort.key,
        dir: sort.dir,
      }),
    initialPageParam: 1,
    getNextPageParam: (last) => (last.has_next ? last.page + 1 : undefined),
    placeholderData: keepPreviousData,
  })

  const typeIndex = useMemo(() => {
    const m = new Map<string, { label: string; props: Map<string, PropertyDefRich> }>()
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
    // Une valeur modifiée peut déplacer la ligne : le serveur retrie. La table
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

  if (!first) return <TableSkeleton rows={8} columns={4} />

  const header = (key: string, label: string) => {
    const active = sort.key === key ? sort.dir : null
    return (
      <th
        key={key}
        className="cursor-pointer select-none"
        aria-sort={active ? (active === 'asc' ? 'ascending' : 'descending') : undefined}
        onClick={() => setSort((s) => nextListViewSort(s, key))}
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
      <div className="mb-4 text-[13px] text-ink/[0.55]" data-testid="list-view-count">
        {t('listViews.count', { count: first.total })}
      </div>
      {first.total === 0 ? (
        <EmptyState testId="list-view-empty" message={t('listViews.empty')} />
      ) : (
        <div className={`-mx-6 overflow-x-auto px-6 ${rows.isFetching ? 'opacity-60' : ''}`}>
          <table className="table">
            <thead>
              <tr>
                {header(TITLE_SORT, t('listViews.titleColumn'))}
                <th>{t('listViews.typeColumn')}</th>
                {first.columns.map((c) => header(c.slug, c.label))}
                <th />
              </tr>
            </thead>
            <tbody>
              {lines.map((line) => (
                <Row
                  key={line.item.id}
                  line={line}
                  ws={ws}
                  block={block}
                  columns={first.columns}
                  typeIndex={typeIndex}
                  isCollapsed={collapsed.has(line.item.id)}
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

interface RowProps {
  line: ListViewLine
  ws: string
  block: string
  columns: ListViewColumn[]
  typeIndex: Map<string, { label: string; props: Map<string, PropertyDefRich> }>
  isCollapsed: boolean
  onToggle: (id: string) => void
  onOpen: (id: string) => void
  onSaved: () => void
}

function Row({ line, ws, block, columns, typeIndex, isCollapsed, onToggle, onOpen, onSaved }: RowProps) {
  const { t } = useTranslation()
  const { item, depth } = line
  const type = item.functional_type_slug ? typeIndex.get(item.functional_type_slug) : undefined
  return (
    <tr className="cursor-pointer" onClick={() => onOpen(item.id)} data-testid={`lv-row-${item.id}`}>
      <td>
        <div className="flex items-center gap-1" style={{ paddingLeft: `${depth * 16}px` }}>
          {item.children.length > 0 ? (
            <button
              type="button"
              onClick={(e) => {
                e.stopPropagation()
                onToggle(item.id)
              }}
              className="w-4 cursor-pointer border-0 bg-transparent p-0 text-gray-500"
              aria-label={isCollapsed ? t('listViews.expand') : t('listViews.collapse')}
              aria-expanded={!isCollapsed}
              data-testid={`lv-toggle-${item.id}`}
            >
              {isCollapsed ? '▸' : '▾'}
            </button>
          ) : (
            <span className="w-4" />
          )}
          <span className="text-sm font-medium">{item.title}</span>
        </div>
      </td>
      <td>
        <span className="text-xs text-ink/[0.55]">{type?.label ?? item.functional_type_slug ?? '—'}</span>
      </td>
      {columns.map((c) => {
        // La colonne n'a de sens que pour les types qui portent la propriété :
        // ailleurs la cellule reste vide, sans contrôle d'édition.
        const def = type?.props.get(c.slug)
        const pv = listViewCell(item, c.slug)
        return (
          <td key={c.slug} data-testid={`lv-cell-${item.id}-${c.slug}`}>
            {def && (
              <InlinePropertyCell
                ws={ws}
                docId={item.id}
                propSlug={c.slug}
                propType={def.type}
                value={pv?.value ?? null}
                allowedSlug={pv?.allowed_value_slug ?? null}
                allowedValues={def.allowed_values}
                editable={!def.behavior}
                onSaved={onSaved}
              />
            )}
          </td>
        )
      })}
      <td>
        <div className="flex justify-end" onClick={(e) => e.stopPropagation()}>
          <a
            href={`/ws/${ws}/blocs/${block}/documents/${item.id}`}
            target="_blank"
            rel="noopener noreferrer"
            className="text-ink/[0.4] hover:text-accent-700"
            title={t('documents.openNewTab')}
            data-testid={`lv-open-newtab-${item.id}`}
          >
            <ArrowSquareOut size={14} weight="duotone" />
          </a>
        </div>
      </td>
    </tr>
  )
}
