import { useState } from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { api } from '../lib/api'
import { formatApiError } from '../lib/apiErrorText'
import {
  describeImportResult,
  questionsOf,
  type ListViewDecisions,
  type ListViewPlanItem,
  type TemplateImportResult,
} from '../lib/listViewPlan'

/** Questions en attente : le dialogue de réponses vue par vue est ouvert. */
export interface PendingViewQuestions {
  template: string
  plan: ListViewPlanItem[]
}

export interface TemplateImportFlow {
  pending: PendingViewQuestions | null
  busy: boolean
  message: string | null
  error: string | null
  /** Lance l'import d'un template : premier import, mise à jour ou réapplication. */
  start: (template: string) => void
  confirm: (decisions: ListViewDecisions) => void
  /** Ferme les questions sans rien importer. */
  cancel: () => void
  clearFeedback: () => void
}

/**
 * Parcours d'import d'un template dans un workspace (ticket T5).
 *
 * TOUT import passe d'abord par un dry_run : il bloque sur un conflit de types
 * (422) avant toute écriture, et annonce le plan des vues de liste. Si ce plan
 * pose des questions (vue modifiée ou supprimée dans un bloc), l'import réel
 * attend les réponses de l'utilisateur et les envoie TOUTES : le défaut du
 * serveur (garder, remettre) ne répond jamais à sa place. Sans question,
 * l'import part aussitôt, avec des décisions vides — il n'y a rien à décider.
 */
export function useTemplateImport(ws: string): TemplateImportFlow {
  const { t } = useTranslation()
  const queryClient = useQueryClient()
  const [pending, setPending] = useState<PendingViewQuestions | null>(null)
  const [message, setMessage] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)

  const url = `/workspaces/${ws}/templates/import`

  const apply = useMutation({
    mutationFn: (vars: { template: string; decisions: ListViewDecisions }) =>
      api.post<TemplateImportResult>(url, {
        template: vars.template,
        list_view_decisions: vars.decisions,
      }),
    onSuccess: (result) => {
      void queryClient.invalidateQueries({ queryKey: ['types-rich', ws] })
      void queryClient.invalidateQueries({ queryKey: ['ws-templates', ws] })
      // Vues déposées, écrasées ou remises : les listes de vues des blocs changent.
      void queryClient.invalidateQueries({ queryKey: ['list-views', ws] })
      setPending(null)
      setError(null)
      setMessage(describeImportResult(result, t))
    },
    // Questions ouvertes : l'erreur s'affiche dans le dialogue, qui reste ouvert
    // avec les réponses déjà données.
    onError: (err: unknown) => setError(formatApiError(err, t)),
  })

  const plan = useMutation({
    mutationFn: (template: string) =>
      api.post<TemplateImportResult>(url, { template, dry_run: true }),
    onMutate: () => {
      setMessage(null)
      setError(null)
    },
    onSuccess: (result, template) => {
      if (questionsOf(result.list_view_plan).length > 0) {
        setPending({ template, plan: result.list_view_plan })
      } else {
        apply.mutate({ template, decisions: {} })
      }
    },
    onError: (err: unknown) => setError(formatApiError(err, t)),
  })

  const busy = plan.isPending || apply.isPending

  return {
    pending,
    busy,
    message,
    error,
    start: (template) => plan.mutate(template),
    confirm: (decisions) => {
      if (pending) apply.mutate({ template: pending.template, decisions })
    },
    cancel: () => {
      // Une requête d'import partie ne se rappelle pas : on ne ferme pas sous elle.
      if (apply.isPending) return
      setPending(null)
      setError(null)
    },
    clearFeedback: () => {
      setMessage(null)
      setError(null)
    },
  }
}
