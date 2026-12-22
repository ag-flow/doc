/**
 * Vue de liste affichée sur la page d'un bloc, et dernière vue choisie, retenue
 * par utilisateur et par bloc (préférence du compte).
 *
 * L'URL prime : elle seule décide quand elle porte un réglage. Sinon la dernière
 * vue choisie se rouvre. Une vue supprimée depuis, ou une préférence illisible ou
 * injoignable, laisse la table par défaut.
 */

import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { listViewsApi, prefsApi, type ListViewOut } from '../lib/api'

/** Vues de liste d'un bloc ; cache partagé entre la page et le sélecteur. */
export function useListViews(ws: string, block: string) {
  return useQuery<ListViewOut[]>({
    queryKey: ['list-views', ws, block],
    queryFn: () => listViewsApi.list(ws, block),
    enabled: Boolean(ws && block),
    staleTime: 60_000,
  })
}

export function useLastListView(ws: string, block: string) {
  const queryClient = useQueryClient()
  const prefKey = `list-view-last:${ws}:${block}`
  const lastKey = ['list-view-last', ws, block]

  // undefined : ni l'URL ni l'utilisateur n'a décidé, c'est la dernière vue qui vaut.
  // null : table par défaut, voulue.
  const [decided, setDecided] = useState<string | null | undefined>(undefined)
  const undecided = decided === undefined

  const last = useQuery<unknown>({
    queryKey: lastKey,
    // Une préférence injoignable ne doit pas empêcher la page de s'ouvrir.
    queryFn: () => prefsApi.get<unknown>(prefKey).then((r) => r.value ?? null, () => null),
    enabled: Boolean(ws && block) && undecided,
    staleTime: Infinity,
  })
  const views = useListViews(ws, block)

  const save = useMutation({
    mutationFn: (viewId: string | null) => prefsApi.set(prefKey, viewId),
    // Un à la fois : deux choix rapides ne s'enregistrent pas dans le désordre.
    scope: { id: prefKey },
  })

  const reopened = views.data?.find((v) => v.id === last.data)?.id ?? null

  return {
    listView: undecided ? reopened : decided,
    /** Vrai tant qu'on ignore quoi afficher : évite de montrer la table par
     *  défaut pour la remplacer aussitôt par la vue. */
    restoring: undecided && (last.isPending || (typeof last.data === 'string' && views.isPending)),
    /** Ce que dit l'URL à l'entrée du bloc ; undefined : elle ne dit rien. */
    setFromUrl: setDecided,
    /** Choix de l'utilisateur : affiché et retenu. */
    select: (viewId: string | null) => {
      setDecided(viewId)
      // En cache aussi : un retour immédiat n'attend pas la fin de l'enregistrement.
      queryClient.setQueryData(lastKey, viewId)
      save.mutate(viewId)
    },
  }
}
