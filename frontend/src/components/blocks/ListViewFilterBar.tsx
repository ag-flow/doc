/**
 * Filtres en tête d'une vue de liste : une rangée de tags par filtre (épic Vues
 * de liste, T3).
 *
 * Chaque rangée vise un type d'objet et montre les valeurs de la propriété POUR
 * CE TYPE, telles que le serveur les rend. Ce composant n'affiche que des tags et
 * remonte les clics : c'est l'appelant qui décide de leur effet (filtrer, ou
 * appliquer une valeur en masse) — le filtrage lui-même est fait par le serveur.
 *
 * En mode « appliquer » (bouton de l'action en masse enfoncé, T4), un tag n'est
 * plus un interrupteur de filtre mais une action : il le dit à l'œil (bordure
 * pointillée) et aux lecteurs d'écran (libellé d'action, pas d'état enfoncé).
 * Les tags actifs restent marqués : ils filtrent toujours.
 */

import { useTranslation } from 'react-i18next'
import type { ListViewActiveTags, ListViewFilter } from '../../lib/api'

interface Props {
  filters: ListViewFilter[]
  active: ListViewActiveTags
  onTag: (index: number, slug: string) => void
  /** Bouton de l'action en masse enfoncé : un clic applique la valeur du tag. */
  applying?: boolean
  disabled?: boolean
}

export function ListViewFilterBar({ filters, active, onTag, applying = false, disabled = false }: Props) {
  const { t } = useTranslation()
  if (filters.length === 0) return null
  return (
    <div className="mb-4 flex flex-col gap-2" data-testid="list-view-filters">
      {filters.map((f) => {
        const on = active[f.index] ?? []
        return (
          <div
            key={f.index}
            className="flex flex-wrap items-center gap-2"
            role="group"
            aria-label={t('listViews.filterOf', { type: f.type_label, property: f.label })}
            data-testid={`lv-filter-${f.index}`}
          >
            <span className="text-[11px] uppercase tracking-[0.09em] text-ink/[0.5]">
              {f.type_label} · {f.label}
            </span>
            {f.values.map((v) => {
              const pressed = on.includes(v.slug)
              return (
                <button
                  key={v.slug}
                  type="button"
                  onClick={() => onTag(f.index, v.slug)}
                  disabled={disabled}
                  className={`tag cursor-pointer gap-1.5 ${pressed ? 'tag-accent' : 'tag-outline'} ${
                    applying ? 'border-dashed' : ''
                  }`}
                  aria-pressed={applying ? undefined : pressed}
                  aria-label={
                    applying ? t('listViews.bulk.applyTag', { value: v.label, type: f.type_label }) : undefined
                  }
                  title={applying ? t('listViews.bulk.applyTag', { value: v.label, type: f.type_label }) : undefined}
                  data-testid={`lv-tag-${f.index}-${v.slug}`}
                >
                  {v.color && (
                    <span
                      aria-hidden
                      className="inline-block h-2 w-2 rounded-full"
                      style={{ backgroundColor: v.color }}
                    />
                  )}
                  {v.label}
                </button>
              )
            })}
          </div>
        )
      })}
    </div>
  )
}
