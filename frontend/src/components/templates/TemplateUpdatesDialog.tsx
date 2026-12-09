import { useEffect, useRef } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { Button } from '../ui/button'
import { formatApiError } from '../../lib/apiErrorText'
import {
  countStatus,
  readyRefs,
  templateUpdatesApi,
  type TemplateUpdateResult,
} from '../../lib/templateUpdates'
import { TemplateUpdateResults } from './TemplateUpdateResults'

/** Ce que la mise à jour change ailleurs dans l'interface : types, vues, versions. */
const AFFECTED = [['template-updates'], ['workspaces'], ['ws-templates'], ['types-rich'], ['list-views']]

/**
 * Mise à jour groupée des templates : aperçu, confirmation, puis bilan — dans la
 * même fenêtre. Seules les entrées que l'aperçu annonce prêtes sont envoyées :
 * le serveur n'exécute que cette liste, après avoir revérifié chaque entrée.
 */
export function TemplateUpdatesDialog({ onClose }: { onClose: () => void }) {
  const { t } = useTranslation()
  const qc = useQueryClient()
  const firstButton = useRef<HTMLButtonElement>(null)

  // Recalculé à chaque ouverture (gcTime 0) : l'aperçu joue la mise à jour sur
  // l'état du moment, un aperçu d'hier ne dit rien de ce qui sera fait.
  const preview = useQuery<TemplateUpdateResult[]>({
    queryKey: ['template-updates-preview'],
    queryFn: templateUpdatesApi.preview,
    gcTime: 0,
  })
  const apply = useMutation({
    mutationFn: templateUpdatesApi.apply,
    onSuccess: () => {
      for (const queryKey of AFFECTED) void qc.invalidateQueries({ queryKey })
    },
  })

  const report = apply.data
  const refs = readyRefs(preview.data ?? [])
  const pending = apply.isPending
  const error = preview.error ?? apply.error

  // Focus sur le premier bouton : « Annuler » à l'aperçu, « Fermer » au bilan.
  useEffect(() => { firstButton.current?.focus() }, [report])
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape' && !pending) onClose() }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [onClose, pending])

  return (
    <div className="dialog-backdrop z-50" data-testid="tpl-updates-dialog">
      <div className="dialog !max-w-2xl" role="dialog" aria-modal="true" aria-labelledby="tpl-updates-title">
        <h4 className="dialog-title" id="tpl-updates-title">
          {t(report ? 'tplUpdates.reportTitle' : 'tplUpdates.title')}
        </h4>
        <div className="dialog-body dialog-scroll max-h-[60vh] overflow-y-auto">
          {report ? (
            <>
              <p className="m-0 mb-3" role="status" data-testid="tpl-updates-summary">
                {t('tplUpdates.summary', {
                  updated: countStatus(report, 'updated'),
                  skipped: countStatus(report, 'skipped'),
                  failed: countStatus(report, 'failed'),
                })}
              </p>
              <TemplateUpdateResults results={report} />
              <p className="m-0 mt-3 text-[13px] text-ink/[0.6]">{t('tplUpdates.reapplyHint')}</p>
            </>
          ) : preview.isLoading ? (
            <p className="m-0">{t('tplUpdates.analysing')}</p>
          ) : preview.data && preview.data.length === 0 ? (
            <p className="m-0" data-testid="tpl-updates-none">{t('tplUpdates.none')}</p>
          ) : preview.data ? (
            <>
              <p className="m-0 mb-3">{t('tplUpdates.intro')}</p>
              <TemplateUpdateResults results={preview.data} />
            </>
          ) : null}
        </div>

        <div aria-live="polite" className="empty:hidden">
          {error && (
            <p className="field-error whitespace-pre-line" data-testid="tpl-updates-error">
              {formatApiError(error, t)}
            </p>
          )}
        </div>

        <div className="dialog-actions">
          {report ? (
            <Button ref={firstButton} onClick={onClose} data-testid="tpl-updates-close">
              {t('common.close')}
            </Button>
          ) : (
            <>
              <Button ref={firstButton} variant="secondary" onClick={onClose} disabled={pending}>
                {t('common.cancel')}
              </Button>
              <Button
                onClick={() => apply.mutate(refs)}
                disabled={pending || refs.length === 0}
                data-testid="tpl-updates-confirm"
              >
                {pending ? t('common.loading') : t('tplUpdates.confirm', { count: refs.length })}
              </Button>
            </>
          )}
        </div>
      </div>
    </div>
  )
}
