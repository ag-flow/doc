import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { ArrowsClockwise } from '@phosphor-icons/react'
import { Button } from '../ui/button'
import { templateUpdatesApi, type TemplateUpdateItem } from '../../lib/templateUpdates'
import { TemplateUpdatesDialog } from './TemplateUpdatesDialog'

/**
 * « Mettre à jour mes templates (N) » — page Workspaces. N'apparaît que s'il y a
 * au moins une mise à jour candidate dans un workspace dont l'utilisateur est
 * propriétaire : le décompte vient du serveur, sans analyse (la fenêtre la fait).
 */
export function TemplateUpdatesButton() {
  const { t } = useTranslation()
  const [open, setOpen] = useState(false)
  const { data: candidates = [] } = useQuery<TemplateUpdateItem[]>({
    queryKey: ['template-updates'],
    queryFn: templateUpdatesApi.list,
  })

  return (
    <>
      {candidates.length > 0 && (
        <Button variant="secondary" onClick={() => setOpen(true)} data-testid="tpl-updates-btn">
          <ArrowsClockwise size={16} weight="duotone" />{' '}
          {t('tplUpdates.button', { count: candidates.length })}
        </Button>
      )}
      {/* Monté tant qu'il est ouvert, même quand le décompte tombe à zéro après
          la mise à jour : le bilan doit rester lisible jusqu'à « Fermer ». */}
      {open && <TemplateUpdatesDialog onClose={() => setOpen(false)} />}
    </>
  )
}
