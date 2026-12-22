/**
 * Copie la référence d'un document depuis une ligne de liste, sans l'ouvrir.
 *
 * Titre ET lien complet : le titre se lit, et l'adresse porte l'espace, le bloc et
 * l'identifiant — de quoi retrouver l'objet hors de docflow (message, agent). Un
 * lien interne `docflow://` ne serait utilisable que dans un document docflow.
 */

import { useTranslation } from 'react-i18next'
import { Copy } from '@phosphor-icons/react'
import { useToast } from './Toast'

interface Props {
  docId: string
  title: string
  /** Chemin du document dans l'application, sans l'origine. */
  path: string
}

export function CopyReferenceButton({ docId, title, path }: Props) {
  const { t } = useTranslation()
  const { toast } = useToast()

  async function copy() {
    try {
      // Pas de `?.` : sans presse-papier (page hors HTTPS), il ferait annoncer
      // une copie qui n'a pas eu lieu.
      await navigator.clipboard.writeText(`${title} — ${window.location.origin}${path}`)
      toast(t('documents.refCopied'), 'success')
    } catch {
      toast(t('documents.refCopyFailed'), 'error')
    }
  }

  return (
    <button
      type="button"
      onClick={(e) => {
        // La ligne entière ouvre le document au clic.
        e.stopPropagation()
        void copy()
      }}
      className="cursor-pointer border-0 bg-transparent p-0 text-ink/[0.4] hover:text-accent-700"
      title={t('documents.copyRef')}
      aria-label={t('documents.copyRefOf', { title })}
      data-testid={`copy-ref-${docId}`}
    >
      <Copy size={14} weight="duotone" />
    </button>
  )
}
