/**
 * État et opération de l'action en masse d'une vue de liste (épic Vues de liste, T4).
 *
 * Cases cochées, bouton enfoncé ou non, message de fin. L'application d'un tag
 * est UNE requête serveur (tout ou rien) : jamais une écriture par objet depuis
 * le navigateur. Le bouton se relâche à la fin, que l'opération ait réussi ou non.
 *
 * Seuls les objets cochés que la vue affiche partent au serveur : un objet coché
 * puis masqué par un filtre n'est plus rendu, il n'est donc plus envoyé — et le
 * serveur refait le contrôle de son côté.
 */

import { useState } from 'react'
import { useMutation } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import {
  listViewsApi,
  type ListViewActiveTags,
  type ListViewBulkSetResult,
  type ListViewFilter,
  type ListViewItem,
} from '../lib/api'
import { formatApiError } from '../lib/apiErrorText'
import { listViewIds, toggleListViewCheck } from '../lib/listViewRows'

/** Message de fin d'opération : bilan, ou raison d'un refus (rien n'a changé). */
export interface BulkNotice {
  kind: 'done' | 'error'
  text: string
}

interface Target {
  filter: ListViewFilter
  value: string
  ids: string[]
}

export function useListViewBulk(
  ws: string,
  block: string,
  viewId: string,
  items: ListViewItem[],
  tags: ListViewActiveTags,
  onDone: () => void,
) {
  const { t } = useTranslation()
  const [checked, setChecked] = useState<ReadonlySet<string>>(new Set())
  const [pressed, setPressed] = useState(false)
  const [notice, setNotice] = useState<BulkNotice | null>(null)

  const shown = listViewIds(items)
  const selection = [...checked].filter((id) => shown.has(id))

  const apply = useMutation({
    mutationFn: ({ filter, value, ids }: Target) =>
      listViewsApi.bulkSet(ws, block, viewId, { filterIndex: filter.index, value, documentIds: ids, tags }),
    onSuccess: (res: ListViewBulkSetResult, { filter }: Target) => {
      setNotice({ kind: 'done', text: summary(res, filter) })
      onDone()
    },
    onError: (err: unknown) => {
      setNotice({ kind: 'error', text: formatApiError(err, t) })
      // Rien n'a changé, mais la vue est peut-être périmée (objet supprimé…).
      onDone()
    },
    onSettled: () => setPressed(false),
  })

  function summary(res: ListViewBulkSetResult, filter: ListViewFilter): string {
    // Rien du type visé parmi les cochés affichés ; un coché masqué entre-temps
    // n'entre pas dans ce cas : il est compté dans le bilan.
    if (res.changed === 0 && res.unchanged === 0 && res.hidden === 0) {
      return t('listViews.bulk.noneOfType', { type: filter.type_label })
    }
    const left = res.unchanged + res.skipped + res.hidden
    return `${t('listViews.bulk.done', { count: res.changed })} · ${t('listViews.bulk.left', { count: left })}`
  }

  /** Bouton enfoncé, clic sur un tag : sa valeur part au serveur en une opération. */
  function applyTag(filter: ListViewFilter, value: string) {
    if (selection.length === 0) {
      setNotice({ kind: 'done', text: t('listViews.bulk.noneChecked') })
      setPressed(false)
      return
    }
    apply.mutate({ filter, value, ids: selection })
  }

  return {
    pressed,
    pending: apply.isPending,
    notice,
    checked,
    checkedCount: selection.length,
    press: () => {
      setNotice(null)
      setPressed((p) => !p)
    },
    toggle: (item: ListViewItem) => setChecked((prev) => toggleListViewCheck(prev, item)),
    uncheckAll: () => setChecked(new Set()),
    applyTag,
  }
}
