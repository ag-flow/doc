import { useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { templatesApi, type TemplateInfo, type TemplateUploadOut } from '../lib/api'
import { formatApiError } from '../lib/apiErrorText'
import { saveBlob, templateFileName } from '../lib/templateFiles'

export interface TemplateFilesNotice {
  /** Template installé par le dernier envoi, avec ses avertissements. */
  uploaded: TemplateUploadOut | null
  error: string | null
}

const EMPTY: TemplateFilesNotice = { uploaded: null, error: null }

/**
 * Entrées / sorties de fichiers de la bibliothèque de templates (ticket T5) :
 * envoi `.yaml` ou `.zip`, téléchargement du fichier source, export JSON aplati.
 *
 * Un seul retour pour les trois : le dernier geste dit s'il a réussi. Un refus
 * de téléchargement s'affiche comme un refus d'envoi — avant, l'export échouait
 * en silence (promesse rejetée sans personne pour l'écouter).
 */
export function useTemplateFiles() {
  const { t } = useTranslation()
  const queryClient = useQueryClient()
  const [uploading, setUploading] = useState(false)
  const [notice, setNotice] = useState<TemplateFilesNotice>(EMPTY)

  const fail = (err: unknown) => setNotice({ uploaded: null, error: formatApiError(err, t) })

  async function upload(file: File) {
    setUploading(true)
    setNotice(EMPTY)
    try {
      const uploaded = await templatesApi.upload(file)
      setNotice({ uploaded, error: null })
      void queryClient.invalidateQueries({ queryKey: ['templates'] })
    } catch (err) {
      // 409 : slug déjà installé — 413/415 : taille, extension — 422 : YAML,
      // héritage, vue citée absente ou invalide, archive hors disposition.
      fail(err)
    } finally {
      setUploading(false)
    }
  }

  /** Fichier source tel qu'installé : `.zip` s'il cite des vues, `.yaml` sinon. */
  async function download(tpl: TemplateInfo) {
    setNotice(EMPTY)
    try {
      const { blob, disposition } = await templatesApi.download(tpl.template)
      saveBlob(blob, templateFileName(tpl, disposition))
    } catch (err) {
      fail(err)
    }
  }

  /** Export aplati (héritage résolu) en JSON : un instantané à lire ou à outiller,
   *  pas un fichier à renvoyer (l'envoi attend la source, `.yaml` ou `.zip`). */
  async function exportJson(slug: string) {
    setNotice(EMPTY)
    try {
      saveBlob(await templatesApi.exportBlob(slug), `${slug}.json`)
    } catch (err) {
      fail(err)
    }
  }

  return { uploading, notice, upload, download, exportJson }
}
