import { useTranslation } from 'react-i18next'
import type { GalleryPullDiff } from '../../lib/api'

function DiffLine({ label, items, testId }: { label: string; items: string[]; testId: string }) {
  if (items.length === 0) return null
  return (
    <p className="m-0 mt-2" data-testid={testId}>
      {label}{' '}
      <span className="[font-family:var(--font-mono)] text-[12px]">{items.join(', ')}</span>
    </p>
  )
}

/** Ce que la mise à jour d'un template depuis la galerie changerait, avant
 *  confirmation : types, propriétés, et vues de liste (ticket T5). « Aucun
 *  changement » ne se dit que si rien de tout cela ne bouge — avant, des vues
 *  modifiées passaient pour une mise à jour sans changement. */
export function GalleryDiffSummary({ diff }: { diff: GalleryPullDiff }) {
  const { t } = useTranslation()
  const unchanged = [
    diff.new_types, diff.new_properties, diff.new_views, diff.changed_views, diff.removed_views,
  ].every((items) => items.length === 0)
  return (
    <>
      <p className="m-0">
        {t('tpl.updateVersion', { from: diff.installed_version ?? '—', to: diff.remote_version })}
      </p>
      <DiffLine label={t('tpl.updateNewTypes')} items={diff.new_types} testId="diff-new-types" />
      <DiffLine label={t('tpl.updateNewProps')} items={diff.new_properties} testId="diff-new-props" />
      <DiffLine label={t('tpl.updateNewViews')} items={diff.new_views} testId="diff-new-views" />
      <DiffLine label={t('tpl.updateChangedViews')} items={diff.changed_views} testId="diff-changed-views" />
      <DiffLine label={t('tpl.updateRemovedViews')} items={diff.removed_views} testId="diff-removed-views" />
      {unchanged && <p className="m-0 mt-2 text-ink/[0.6]">{t('tpl.updateNoChange')}</p>}
    </>
  )
}
