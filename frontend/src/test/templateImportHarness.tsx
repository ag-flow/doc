/**
 * Banc d'essai du parcours d'import d'un template dans TypesAdmin (ticket T5).
 *
 * Le fichier de test qui l'utilise DOIT mocker `../lib/api` (`vi.mock`) : les
 * gestes ci-dessous pilotent ce mock. Les réponses reproduisent le contrat réel
 * de `POST /workspaces/{ws}/templates/import` — toutes les clés d'une ligne de
 * plan sont sérialisées, à `null` quand le serveur n'a rien à en dire.
 */
import { vi } from 'vitest'
import { render, screen, fireEvent } from '@testing-library/react'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { api } from '../lib/api'
import { TypesAdmin } from '../pages/TypesAdmin'
import type { ListViewPlanItem, TemplateImportResult } from '../lib/listViewPlan'

export const IMPORT_URL = '/workspaces/my-ws/templates/import'

/** Ligne de plan telle que la sérialise le serveur (toutes les clés présentes). */
export function line(
  over: Partial<ListViewPlanItem> & Pick<ListViewPlanItem, 'block' | 'view' | 'plan'>,
): ListViewPlanItem {
  return {
    action: 'none', decision: null, document_id: null, document_slug: null,
    locally_modified: null, template_changed: null, ...over,
  }
}

export function result(plan: ListViewPlanItem[], over: Partial<TemplateImportResult> = {}): TemplateImportResult {
  return { applied: false, no_op: true, adds: 0, soft_updates: 0, list_view_plan: plan, ...over }
}

/** Dry_run d'un rejeu : la vue « backlog » a été modifiée dans le bloc, « bugs »
 *  y a été supprimée. Le serveur annonce ses DÉFAUTS (keep / restore) : ce ne
 *  sont pas des réponses de l'utilisateur. */
export const PLAN_WITH_QUESTIONS = [
  line({ block: 'epics', view: 'backlog', plan: 'ask_overwrite', action: 'kept', decision: 'keep',
    document_id: '6f1c2f9e-4f7b-4d8e-9a51-1f0c6c0b8a11', locally_modified: true, template_changed: false }),
  line({ block: 'epics', view: 'bugs', plan: 'ask_restore', action: 'restored', decision: 'restore' }),
  line({ block: 'roadmap', view: 'backlog', plan: 'skipped_manual' }),
  line({ block: 'docs', view: 'documentation', plan: 'unchanged',
    document_id: '0b7e3c55-8d0f-4a51-b3c2-7f9e2d1a4c66' }),
]

/** Workspace où `agile-basic` v6 est installé. À jour (`latest` 6) : « Réappliquer »
 *  s'offre ; plus récent sur le serveur : « Mettre à jour ». */
export function mockInstalledWorkspace(latest = 6) {
  vi.mocked(api.get).mockImplementation((url: string) => {
    if (url === '/templates') {
      return Promise.resolve([{
        template: 'agile-basic', label: 'Projet agile', version: latest, path: 'agile-basic.yaml',
        concrete_types: 2, type_slugs: ['epic', 'feature'], blocks_count: 2,
        list_views: ['backlog', 'bugs'],
      }])
    }
    if (url === '/workspaces/my-ws/templates') {
      return Promise.resolve([{ template: 'agile-basic', version: 6, imported_at: '2026-12-09T08:00:00Z' }])
    }
    return Promise.resolve([
      { slug: 'epic', label: 'Epic', parent_slug: null, id: '1', source_template: 'agile-basic', properties: [] },
    ])
  })
}

/** Réponses du serveur : le dry_run rend `dryPlan`, l'import réel `applied`. */
export function mockImport(dryPlan: ListViewPlanItem[], applied: TemplateImportResult) {
  vi.mocked(api.post).mockImplementation((_url: string, body: unknown) =>
    Promise.resolve((body as { dry_run?: boolean }).dry_run ? result(dryPlan) : applied),
  )
}

export function renderPage() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={['/ws/my-ws/types']}>
        <Routes>
          <Route path="/ws/:wsSlug/types" element={<TypesAdmin />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

/** Clique « Réappliquer » et attend le dialogue des questions. */
export async function reapply() {
  fireEvent.click(await screen.findByTestId('tpl-reapply-agile-basic'))
  return screen.findByTestId('lv-questions-dialog')
}
