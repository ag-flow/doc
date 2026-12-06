/**
 * Espace « Vues de liste » d'un bloc (épic Vues de liste, T1).
 *
 * Liste les vues de liste du bloc et permet d'en créer une — un document de
 * grammaire `list-view`, ouvert ensuite dans l'éditeur de document (on l'écrit
 * à la main, décision D13). DISTINCT des « vues enregistrées » (`saved_view`,
 * `viewsApi`) : aucune réutilisation croisée. L'affichage de la vue elle-même
 * est le ticket suivant (T2).
 */

import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useNavigate } from 'react-router-dom'
import { listViewsApi, type ListViewOut } from '../../lib/api'

// Squelette valide : un niveau sans `IN` (affiche tout), à compléter dans l'éditeur.
const _SKELETON = 'name: Nouvelle vue\nlevels:\n  - {}\n'

export function ListViewsPanel({ ws, block }: { ws: string; block: string }) {
  const navigate = useNavigate()
  const queryClient = useQueryClient()

  const { data: views = [] } = useQuery<ListViewOut[]>({
    queryKey: ['list-views', ws, block],
    queryFn: () => listViewsApi.list(ws, block),
    enabled: Boolean(ws && block),
    staleTime: 60_000,
  })

  function openView(id: string) {
    void navigate(`/ws/${ws}/blocs/${block}/documents/${id}`)
  }

  const create = useMutation({
    mutationFn: () =>
      listViewsApi.create(ws, block, { title: 'Nouvelle vue', content: _SKELETON }),
    onSuccess: (view) => {
      void queryClient.invalidateQueries({ queryKey: ['list-views', ws, block] })
      openView(view.id)
    },
  })

  return (
    <div className="mb-4 flex flex-wrap items-center gap-2" data-testid="list-views">
      <span className="text-[11px] uppercase tracking-[0.09em] text-ink/[0.5]">
        Vues de liste
      </span>
      {views.map((v) => (
        <button
          key={v.id}
          type="button"
          onClick={() => openView(v.id)}
          className="tag tag-outline"
          data-testid={`open-list-view-${v.id}`}
        >
          {v.title}
        </button>
      ))}
      <button
        type="button"
        onClick={() => create.mutate()}
        disabled={create.isPending}
        className="tag tag-outline"
        data-testid="new-list-view-btn"
      >
        + Nouvelle vue de liste
      </button>
    </div>
  )
}
