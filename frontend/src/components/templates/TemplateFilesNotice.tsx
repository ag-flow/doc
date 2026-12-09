import { useTranslation } from 'react-i18next'
import { ErrorLine } from '../ui/states'
import type { TemplateFilesNotice as Notice } from '../../hooks/useTemplateFiles'

/** Retour du dernier geste sur un fichier de template : refus lisible, ou
 *  template installé avec les fichiers de l'archive qui ont été ignorés. */
export function TemplateFilesNotice({ notice }: { notice: Notice }) {
  const { t } = useTranslation()
  const { uploaded, error } = notice
  return (
    <>
      <ErrorLine message={error} testId="tpl-import-error" />
      <div aria-live="polite" className="empty:hidden">
        {uploaded && (
          <div className="mb-5 text-[14px] text-accent-700" data-testid="tpl-upload-notice">
            <p className="m-0">
              {t('tpl.uploaded', { template: uploaded.template, version: uploaded.version })}
            </p>
            {uploaded.warnings.length > 0 && (
              <div className="mt-1 text-ink/[0.7]" data-testid="tpl-upload-warnings">
                <p className="m-0">{t('tpl.uploadWarnings')}</p>
                <ul className="m-0 pl-5 [font-family:var(--font-mono)] text-[12px]">
                  {uploaded.warnings.map((w) => <li key={w}>{w}</li>)}
                </ul>
              </div>
            )}
          </div>
        )}
      </div>
    </>
  )
}
