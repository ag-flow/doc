/**
 * Fichiers de templates côté navigateur (ticket T5) : ce que l'envoi accepte, le
 * nom du fichier téléchargé, et le déclenchement du téléchargement.
 *
 * Disposition de flux tranchée côté serveur : un template qui cite des vues
 * circule en `.zip` (`<slug>.yaml` + `<slug>.views/<vue>.yaml`), sans vue en
 * `.yaml` seul. Le serveur reste juge de ce qu'il accepte (415 sinon) : `accept`
 * ne fait que guider le sélecteur de fichier.
 */

import type { TemplateInfo } from './api'

export const TEMPLATE_UPLOAD_ACCEPT =
  '.yaml,.yml,.zip,text/yaml,application/x-yaml,application/yaml,application/zip'

/** Nom proposé par un en-tête `Content-Disposition` ; la forme encodée
 *  `filename*` (RFC 6266) prime sur `filename`. `null` si aucun nom. */
export function filenameFromDisposition(header: string | null): string | null {
  if (!header) return null
  const encoded = /filename\*\s*=\s*[^']*'[^']*'([^;]+)/i.exec(header)
  if (encoded) {
    try {
      return decodeURIComponent(encoded[1].trim())
    } catch {
      // Encodage invalide : on se rabat sur `filename`.
    }
  }
  const plain = /filename\s*=\s*(?:"([^"]*)"|([^;]+))/i.exec(header)
  const name = (plain?.[1] ?? plain?.[2])?.trim()
  return name ? name : null
}

/** Nom du fichier téléchargé : celui du serveur, sinon déduit de la disposition
 *  de flux (`.zip` si le template cite des vues, `.yaml` sinon). */
export function templateFileName(tpl: TemplateInfo, disposition: string | null): string {
  return filenameFromDisposition(disposition)
    ?? `${tpl.template}.${tpl.list_views.length > 0 ? 'zip' : 'yaml'}`
}

/** Remet un Blob au navigateur comme téléchargement nommé. Le fichier a été
 *  récupéré par un appel authentifié (cookie de session) : un simple lien vers
 *  l'URL d'API ne porterait pas d'erreur lisible en cas de refus. */
export function saveBlob(blob: Blob, filename: string): void {
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = filename
  document.body.appendChild(a)
  a.click()
  a.remove()
  URL.revokeObjectURL(url)
}
