/**
 * Barre de l'action en masse d'une vue de liste (épic Vues de liste, T4).
 *
 * Un bouton à deux états : relâché, les tags filtrent ; enfoncé, cliquer un tag
 * applique sa valeur aux objets cochés de son type. Le bouton ne se relâche pas
 * ici : c'est l'appelant qui le relâche à la fin de l'opération, réussie ou non,
 * pour qu'un clic suivant pensé comme un filtre ne modifie rien par erreur.
 */

import { useTranslation } from 'react-i18next'
import type { BulkNotice } from '../../hooks/useListViewBulk'
import { Button } from '../ui/button'

interface Props {
  pressed: boolean
  pending: boolean
  /** Objets cochés parmi ceux que la vue affiche. */
  checkedCount: number
  notice: BulkNotice | null
  onPress: () => void
  onUncheckAll: () => void
}

export function ListViewBulkBar({ pressed, pending, checkedCount, notice, onPress, onUncheckAll }: Props) {
  const { t } = useTranslation()
  return (
    <div className="mb-3 flex flex-col gap-2">
      <div className="flex flex-wrap items-center gap-3" data-testid="lv-bulk-bar">
        <Button
          variant={pressed ? 'primary' : 'secondary'}
          size="sm"
          aria-pressed={pressed}
          onClick={onPress}
          disabled={pending}
          data-testid="lv-bulk-btn"
        >
          {pending ? t('listViews.bulk.pending') : t('listViews.bulk.button')}
        </Button>
        <span className="text-[13px] text-ink/[0.55]" data-testid="lv-checked-count">
          {t('listViews.bulk.checked', { count: checkedCount })}
        </span>
        {checkedCount > 0 && (
          <Button variant="ghost" size="sm" onClick={onUncheckAll} data-testid="lv-uncheck-all">
            {t('listViews.bulk.uncheckAll')}
          </Button>
        )}
        {pressed && !pending && (
          <span className="text-[13px] text-accent-700" data-testid="lv-bulk-hint">
            {t('listViews.bulk.hint')}
          </span>
        )}
      </div>
      {notice && (
        <p
          role={notice.kind === 'error' ? 'alert' : 'status'}
          className={`whitespace-pre-line text-[13px] ${notice.kind === 'error' ? 'text-red-700' : 'text-ink/[0.7]'}`}
          data-testid="lv-bulk-notice"
        >
          {notice.text}
        </p>
      )}
    </div>
  )
}
