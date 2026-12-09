import { useTranslation } from 'react-i18next'
import { Tag } from '../ui/tag'
import {
  groupByWorkspace,
  type TemplateUpdateResult,
  type UpdateStatus,
} from '../../lib/templateUpdates'

/** Couleur de l'étiquette par statut : magenta réservé à ce qui n'a pas pu se faire. */
const STATUS_TAG: Record<UpdateStatus, 'accent' | 'accent-2' | 'neutral'> = {
  ready: 'accent',
  updated: 'accent',
  blocked: 'accent-2',
  failed: 'accent-2',
  skipped: 'neutral',
}

/**
 * Entrées de la mise à jour groupée, par workspace, dans l'ordre d'exécution :
 * l'aperçu (ce qui serait fait) comme le bilan (ce qui l'a été). Chaque entrée dit
 * son changement de version, son statut, sa raison s'il y en a une, et les vues de
 * liste que la règle prudente laisse telles quelles.
 */
export function TemplateUpdateResults({ results }: { results: TemplateUpdateResult[] }) {
  const { t } = useTranslation()
  return (
    <div className="flex flex-col gap-4">
      {groupByWorkspace(results).map((group) => (
        <section key={group.workspace} data-testid={`tpl-updates-ws-${group.workspace}`}>
          <h5 className="m-0 text-[11px] uppercase tracking-[0.09em] text-ink/[0.5]">
            {group.label}
          </h5>
          <ul className="m-0 mt-1 list-none p-0">
            {group.results.map((r) => (
              <li
                key={r.template}
                className="border-t border-[var(--color-divider)] py-2"
                data-testid={`tpl-update-${r.workspace}-${r.template}`}
              >
                <div className="flex flex-wrap items-baseline gap-2">
                  <span className="font-[600]">{r.template_label ?? r.template}</span>
                  <span className="text-[13px] text-ink/[0.6]">
                    {t('tplUpdates.version', { from: r.from_version, to: r.to_version })}
                  </span>
                  <Tag variant={STATUS_TAG[r.status]} className="ml-auto">
                    {t(`tplUpdates.status.${r.status}`)}
                  </Tag>
                </div>
                {r.reason && (
                  <p className="m-0 mt-1 text-[13px] text-accent-2-700" data-testid="tpl-update-reason">
                    {r.reason}
                  </p>
                )}
                {r.adds > 0 && (
                  <p className="m-0 mt-1 text-[13px] text-ink/[0.6]">
                    {t('tplUpdates.adds', { count: r.adds })}
                  </p>
                )}
                {r.untouched_views.length > 0 && (
                  <ul className="m-0 mt-1 list-none p-0 text-[13px] text-ink/[0.7]">
                    {r.untouched_views.map((v) => (
                      <li key={`${v.block}:${v.view}`} data-testid={`tpl-untouched-${v.block}:${v.view}`}>
                        {t(`tplUpdates.untouched.${v.situation}`, { block: v.block, view: v.view })}
                      </li>
                    ))}
                  </ul>
                )}
              </li>
            ))}
          </ul>
        </section>
      ))}
    </div>
  )
}
