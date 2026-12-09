/**
 * Sélecteur des vues de liste d'un bloc (épic Vues de liste, T1 puis T2).
 *
 * Choisir une vue l'AFFICHE à la place de la table par défaut (T2) ; « Vue par
 * défaut » y revient ; « Modifier la vue » ouvre son document, qu'on écrit à la
 * main (décision D13). Créer une vue l'ouvre aussitôt dans l'éditeur. DISTINCT
 * des « vues enregistrées » (`saved_view`, `viewsApi`) : aucune réutilisation
 * croisée.
 */

import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useNavigate } from 'react-router-dom'
import { useTranslation } from 'react-i18next'
import { listViewsApi, type ListViewOut } from '../../lib/api'

// Squelette valide : un niveau sans `IN` (affiche tout), à compléter dans l'éditeur.
const _SKELETON = 'name: Nouvelle vue\nlevels:\n  - {}\n'

interface Props {
  ws: string
  block: string
  /** Vue affichée ; null : la table par défaut. */
  selected: string | null
  onSelect: (viewId: string | null) => void
}

export function ListViewsPanel({ ws, block, selected, onSelect }: Props) {
  const { t } = useTranslation()
  const navigate = useNavigate()
  const queryClient = useQueryClient()

  const { data: views = [] } = useQuery<ListViewOut[]>({
    queryKey: ['list-views', ws, block],
    queryFn: () => listViewsApi.list(ws, block),
    enabled: Boolean(ws && block),
    staleTime: 60_000,
  })

  function openViewDocument(id: string) {
    void navigate(`/ws/${ws}/blocs/${block}/documents/${id}`)
  }

  const create = useMutation({
    mutationFn: () =>
      listViewsApi.create(ws, block, { title: t('listViews.newTitle'), content: _SKELETON }),
    onSuccess: (view) => {
      void queryClient.invalidateQueries({ queryKey: ['list-views', ws, block] })
      openViewDocument(view.id)
    },
  })

  const chip = (active: boolean) => (active ? 'tag tag-accent cursor-pointer' : 'tag tag-outline cursor-pointer')

  return (
    <div className="mb-4 flex flex-wrap items-center gap-2" data-testid="list-views">
      <span className="text-[11px] uppercase tracking-[0.09em] text-ink/[0.5]">
        {t('listViews.title')}
      </span>
      {/* « Vue par défaut » n'a de sens que s'il existe une autre vue à quitter. */}
      {views.length > 0 && (
        <button
          type="button"
          onClick={() => onSelect(null)}
          className={chip(selected === null)}
          aria-pressed={selected === null}
          data-testid="default-list-view-btn"
        >
          {t('listViews.default')}
        </button>
      )}
      {views.map((v) => (
        <button
          key={v.id}
          type="button"
          onClick={() => onSelect(v.id)}
          className={chip(selected === v.id)}
          aria-pressed={selected === v.id}
          data-testid={`open-list-view-${v.id}`}
        >
          {v.title}
        </button>
      ))}
      {selected !== null && (
        <button
          type="button"
          onClick={() => openViewDocument(selected)}
          className="tag tag-outline cursor-pointer"
          data-testid="edit-list-view-btn"
        >
          {t('listViews.edit')}
        </button>
      )}
      <button
        type="button"
        onClick={() => create.mutate()}
        disabled={create.isPending}
        className="tag tag-outline cursor-pointer"
        data-testid="new-list-view-btn"
      >
        {t('listViews.new')}
      </button>
    </div>
  )
}
