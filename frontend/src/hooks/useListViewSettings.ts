/**
 * Tags actifs et tri d'une vue de liste, retenus par utilisateur et par vue.
 *
 * Préférence serveur (`prefsApi`) : elle suit le compte d'un poste à l'autre. Une
 * préférence absente ou injoignable laisse les réglages par défaut : elle ne doit
 * jamais empêcher la vue de s'ouvrir.
 */

import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { listViewsApi, prefsApi, type ListViewFilter } from '../lib/api'
import { DEFAULT_LIST_VIEW_SORT } from '../lib/listViewRows'
import {
  DEFAULT_LIST_VIEW_SETTINGS,
  resolveListViewSettings,
  toSavedListViewSettings,
  type ListViewSettings,
  type SavedListViewSettings,
} from '../lib/listViewSettings'

export function useListViewSettings(ws: string, block: string, viewId: string) {
  const queryClient = useQueryClient()
  const prefKey = `list-view:${viewId.toLowerCase()}`
  const savedKey = ['list-view-saved-settings', prefKey]
  const currentKey = ['list-view-settings', ws, block, viewId]

  const restored = useQuery({
    queryKey: currentKey,
    queryFn: async (): Promise<ListViewSettings> => {
      try {
        // Un réglage changé à l'instant est peut-être encore en vol vers le
        // serveur : la copie locale, si elle existe, est la plus fraîche.
        const local = queryClient.getQueryData<SavedListViewSettings | null>(savedKey)
        const saved = local !== undefined ? local : (await prefsApi.get<SavedListViewSettings>(prefKey)).value
        if (!saved) return DEFAULT_LIST_VIEW_SETTINGS
        // Sans tag ni tri, donc jamais refusée pour un réglage périmé : elle dit
        // quels filtres et colonnes la vue a aujourd'hui.
        const { key: sort, dir } = DEFAULT_LIST_VIEW_SORT
        const view = await listViewsApi.rows(ws, block, viewId, { page: 1, pageSize: 1, sort, dir })
        return resolveListViewSettings(saved, view.filters, view.columns)
      } catch {
        // Une vue en erreur le dira elle-même en chargeant ses lignes.
        return DEFAULT_LIST_VIEW_SETTINGS
      }
    },
    // Relu à chaque ouverture (la vue a pu être modifiée), jamais en cours de
    // visite : les réglages ne changent pas sous les yeux de l'utilisateur.
    staleTime: Infinity,
    gcTime: 0,
  })

  const save = useMutation({
    mutationFn: (saved: SavedListViewSettings | null) => prefsApi.set(prefKey, saved),
    // Un à la fois : deux clics rapides ne s'enregistrent pas dans le désordre.
    scope: { id: prefKey },
  })

  /** Applique un changement et le retient. `patch` part de l'état COURANT (lu en
   *  cache, pas dans une capture de rendu) : deux clics rapides se cumulent. */
  function change(
    patch: (current: ListViewSettings) => Partial<ListViewSettings>,
    filters: ListViewFilter[],
  ) {
    const current = queryClient.getQueryData<ListViewSettings>(currentKey) ?? DEFAULT_LIST_VIEW_SETTINGS
    const next = { ...current, ...patch(current) }
    const saved = toSavedListViewSettings(next, filters)
    queryClient.setQueryData(currentKey, next)
    queryClient.setQueryData(savedKey, saved)
    save.mutate(saved)
  }

  return { ...(restored.data ?? DEFAULT_LIST_VIEW_SETTINGS), ready: restored.isSuccess, change }
}
