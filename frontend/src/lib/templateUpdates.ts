import { api } from './api'

/**
 * Mise à jour groupée des templates des workspaces dont l'utilisateur est
 * propriétaire (`/api/me/template-updates`). Le serveur décide du périmètre, de
 * l'ordre (dépendances d'abord) et applique la règle prudente aux vues de liste :
 * l'écran ne fait qu'annoncer, confirmer et rendre le bilan.
 */

/** Mise à jour candidate : la bibliothèque porte une version plus récente. */
export interface TemplateUpdateItem {
  workspace: string
  workspace_label: string
  template: string
  template_label: string
  from_version: number
  to_version: number
}

/** Vue de liste laissée telle quelle : modifiée (gardée) ou supprimée (pas remise). */
export interface UntouchedView {
  block: string
  view: string
  situation: 'modified' | 'deleted'
}

/** Aperçu : ready / blocked. Exécution : updated / skipped / failed. */
export type UpdateStatus = 'ready' | 'blocked' | 'updated' | 'skipped' | 'failed'

export interface TemplateUpdateResult {
  workspace: string
  /** Absent pour une entrée ignorée hors du périmètre : rien à révéler. */
  workspace_label: string | null
  template: string
  template_label: string | null
  from_version: number
  to_version: number
  status: UpdateStatus
  reason: string | null
  adds: number
  soft_updates: number
  untouched_views: UntouchedView[]
}

export interface TemplateUpdateRef {
  workspace: string
  template: string
  from_version: number
  to_version: number
}

const BASE = '/me/template-updates'

export const templateUpdatesApi = {
  list: () => api.get<TemplateUpdateItem[]>(BASE),
  preview: () => api.get<TemplateUpdateResult[]>(`${BASE}/preview`),
  apply: (items: TemplateUpdateRef[]) =>
    api.post<TemplateUpdateResult[]>(`${BASE}/apply`, { items }),
}

/** Ce qui est confirmé : les seules entrées que l'aperçu annonce `ready`. */
export function readyRefs(results: TemplateUpdateResult[]): TemplateUpdateRef[] {
  return results
    .filter((r) => r.status === 'ready')
    .map(({ workspace, template, from_version, to_version }) => ({
      workspace, template, from_version, to_version,
    }))
}

export interface WorkspaceGroup {
  workspace: string
  label: string
  results: TemplateUpdateResult[]
}

/** Groupé par workspace, dans l'ordre rendu par le serveur (l'ordre d'exécution). */
export function groupByWorkspace(results: TemplateUpdateResult[]): WorkspaceGroup[] {
  const groups: WorkspaceGroup[] = []
  for (const r of results) {
    const last = groups[groups.length - 1]
    if (last && last.workspace === r.workspace) last.results.push(r)
    else groups.push({ workspace: r.workspace, label: r.workspace_label ?? r.workspace, results: [r] })
  }
  return groups
}

export function countStatus(results: TemplateUpdateResult[], status: UpdateStatus): number {
  return results.filter((r) => r.status === status).length
}
