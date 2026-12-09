/**
 * Mise en forme lisible d'une erreur d'API — un seul endroit pour tous les écrans.
 *
 * Le `detail` d'un refus est une chaîne OU un objet : `{message, file, issues}`
 * (vue de template absente ou invalide), `{message, entry}` (entrée d'archive),
 * `{message, issues}` (décisions de vues refusées ; vue de liste invalide, dont
 * chaque problème est un objet `{path, message}`), `{message, conflicts}`
 * (conflits d'import), `{message, blocks}` (template utilisé). `ApiError.message`
 * n'en garde que le message : le reste — CE QU'IL FAUT CORRIGER — se perdait, ou
 * finissait en « [object Object] » chez qui affichait le détail brut.
 *
 * La lecture se fait par la forme (un champ `detail`), pas par `instanceof
 * ApiError` : une erreur venue d'un autre chemin d'appel reste lisible.
 */

import type { TFunction } from 'i18next'

export interface ApiErrorParts {
  message: string
  /** Fichier à corriger (relatif à la bibliothèque de templates). */
  file: string | null
  /** Entrée fautive d'une archive. */
  entry: string | null
  /** Problèmes de détail, un par ligne lisible. */
  issues: string[]
  conflicts: { path: string; detail: string }[]
  /** Blocs qui empêchent l'opération (« workspace / bloc »). */
  blocks: string[]
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}

function textOrNull(value: unknown): string | null {
  return typeof value === 'string' && value !== '' ? value : null
}

/** Ne garde que les éléments texte : un élément inattendu est écarté plutôt que
 *  rendu en « [object Object] ». */
function texts(value: unknown): string[] {
  return Array.isArray(value) ? value.filter((v): v is string => typeof v === 'string') : []
}

/** Problèmes de détail : du texte, ou des objets `{path?, message}` (vue de liste
 *  invalide) rendus « chemin : message » — le chemin dit OÙ corriger. */
function issuesOf(value: unknown): string[] {
  if (!Array.isArray(value)) return []
  return value
    .map((issue) => {
      if (typeof issue === 'string') return issue
      if (!isRecord(issue)) return null
      const message = textOrNull(issue.message)
      if (message === null) return null
      const path = textOrNull(issue.path)
      return path ? `${path} : ${message}` : message
    })
    .filter((v): v is string => v !== null)
}

function conflictsOf(value: unknown): ApiErrorParts['conflicts'] {
  if (!Array.isArray(value)) return []
  return value
    .filter(isRecord)
    .map((c) => ({ path: textOrNull(c.path), detail: textOrNull(c.detail) }))
    .filter((c): c is { path: string; detail: string } => c.path !== null && c.detail !== null)
}

/** Décompose une erreur ; `fallback` sert quand elle ne porte aucun message. */
export function describeApiError(err: unknown, fallback: string): ApiErrorParts {
  const detail = isRecord(err) && 'detail' in err ? err.detail : null
  const body = isRecord(detail) ? detail : {}
  const message = textOrNull(body.message)
    ?? (err instanceof Error ? textOrNull(err.message) : null)
    ?? fallback
  return {
    message,
    file: textOrNull(body.file),
    entry: textOrNull(body.entry),
    issues: issuesOf(body.issues),
    conflicts: conflictsOf(body.conflicts),
    blocks: texts(body.blocks),
  }
}

/** Texte sur plusieurs lignes (à rendre en `whitespace-pre-line`) : le message,
 *  puis le fichier ou l'entrée, puis un problème par ligne. */
export function formatApiError(err: unknown, t: TFunction): string {
  const parts = describeApiError(err, t('error.generic'))
  const item = (text: string) => t('error.item', { text })
  const lines = [parts.message]
  if (parts.file) lines.push(t('error.file', { file: parts.file }))
  if (parts.entry) lines.push(t('error.entry', { entry: parts.entry }))
  lines.push(...parts.issues.map(item))
  lines.push(...parts.conflicts.map((c) => item(t('error.conflict', c))))
  if (parts.blocks.length > 0) lines.push(t('error.blocks'), ...parts.blocks.map(item))
  return lines.join('\n')
}
