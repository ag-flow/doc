/**
 * Une ligne d'une vue de liste (épic Vues de liste, T2), de gauche à droite :
 * case à cocher de l'action en masse (T4), type, colonnes de listes fermées
 * (statut…), titre indenté selon le niveau avec son chevron de repli, autres
 * colonnes de la vue, copie de la référence, lien d'ouverture. Les cellules s'éditent en place pour les
 * types qui portent la propriété.
 */

import { useTranslation } from 'react-i18next'
import { ArrowSquareOut } from '@phosphor-icons/react'
import type { ListViewColumn, ListViewItem, PropertyDefRich } from '../../lib/api'
import { listViewCell, splitListViewColumns, type ListViewLine } from '../../lib/listViewRows'
import { CopyReferenceButton } from '../CopyReferenceButton'
import { InlinePropertyCell } from '../InlinePropertyCell'

/** Type d'objet → libellé et définitions de propriétés (pour l'édition en place). */
export type ListViewTypeIndex = Map<string, { label: string; props: Map<string, PropertyDefRich> }>

export interface RowProps {
  line: ListViewLine
  ws: string
  block: string
  columns: ListViewColumn[]
  typeIndex: ListViewTypeIndex
  isCollapsed: boolean
  /** La vue a des filtres : la ligne porte une case de l'action en masse. */
  selectable: boolean
  isChecked: boolean
  onCheck: (item: ListViewItem) => void
  onToggle: (id: string) => void
  onOpen: (id: string) => void
  onSaved: () => void
}

export function ListViewRow({
  line,
  ws,
  block,
  columns,
  typeIndex,
  isCollapsed,
  selectable,
  isChecked,
  onCheck,
  onToggle,
  onOpen,
  onSaved,
}: RowProps) {
  const { t } = useTranslation()
  const { item, depth } = line
  const docPath = `/ws/${ws}/blocs/${block}/documents/${item.id}`
  const type = item.functional_type_slug ? typeIndex.get(item.functional_type_slug) : undefined
  const { lead, rest } = splitListViewColumns(columns)

  const cell = (c: ListViewColumn) => {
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
  }

  return (
    <tr className="cursor-pointer" onClick={() => onOpen(item.id)} data-testid={`lv-row-${item.id}`}>
      {selectable && (
        <td className="w-8" onClick={(e) => e.stopPropagation()}>
          <input
            type="checkbox"
            className="cursor-pointer"
            checked={isChecked}
            onChange={() => onCheck(item)}
            aria-label={t('listViews.bulk.check', { title: item.title })}
            data-testid={`lv-check-${item.id}`}
          />
        </td>
      )}
      <td className="whitespace-nowrap">
        <span className="text-xs text-ink/[0.55]">{type?.label ?? item.functional_type_slug ?? '—'}</span>
      </td>
      {lead.map(cell)}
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
      {rest.map(cell)}
      <td>
        <div className="flex items-center justify-end gap-2" onClick={(e) => e.stopPropagation()}>
          <CopyReferenceButton docId={item.id} title={item.title} path={docPath} />
          <a
            href={docPath}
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
