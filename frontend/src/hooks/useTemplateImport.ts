import { useRef, useState } from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { api } from '../lib/api'
import { formatApiError } from '../lib/apiErrorText'
import {
  carryOverAnswers,
  describeImportResult,
  isStalePlanRefusal,
  questionsOf,
  type ListViewDecisions,
  type ListViewPlanItem,
  type ListViewQuestion,
  type TemplateImportResult,
} from '../lib/listViewPlan'

/** Questions en attente : le dialogue de réponses vue par vue est ouvert. */
export interface PendingViewQuestions {
  template: string
  plan: ListViewPlanItem[]
  /** Réponses de départ : vides, sauf celles reprises d'une analyse périmée. */
  answers: ListViewDecisions
  /** Vrai quand la situation a changé depuis l'analyse précédente. */
  changed: boolean
  /** Change à chaque nouveau plan : sert de `key` au dialogue, qui repart de `answers`. */
  revision: number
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

/** Analyse périmée : les questions posées et les réponses envoyées. */
interface Previous {
  questions: ListViewQuestion[]
  decisions: ListViewDecisions
}

/**
 * Parcours d'import d'un template dans un workspace (ticket T5).
 *
 * TOUT import passe d'abord par un dry_run : il bloque sur un conflit de types
 * (422) avant toute écriture, et annonce le plan des vues de liste. Si ce plan
 * pose des questions (vue modifiée ou supprimée dans un bloc), l'import réel
 * attend les réponses de l'utilisateur et les envoie TOUTES. Sans question,
 * l'import part aussitôt, avec des décisions vides.
 *
 * L'import réel exige ces réponses (`require_list_view_decisions`) : si la
 * situation a changé depuis le dry_run, une question nouvelle n'est pas tranchée
 * par le défaut du serveur (garder, remettre) — il refuse sans rien écrire. On
 * refait alors l'analyse et on repose les questions, en reprenant les réponses
 * qui s'appliquent encore.
 */
export function useTemplateImport(ws: string): TemplateImportFlow {
  const { t } = useTranslation()
  const queryClient = useQueryClient()
  const [pending, setPending] = useState<PendingViewQuestions | null>(null)
  const [message, setMessage] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const revision = useRef(0)

  const url = `/workspaces/${ws}/templates/import`

  const ask = (template: string, plan: ListViewPlanItem[], previous?: Previous) =>
    setPending({
      template,
      plan,
      answers: previous ? carryOverAnswers(previous.questions, previous.decisions, plan) : {},
      changed: previous !== undefined,
      revision: ++revision.current,
    })

  const apply = useMutation({
    mutationFn: (vars: { template: string; decisions: ListViewDecisions; questions: ListViewQuestion[] }) =>
      api.post<TemplateImportResult>(url, {
        template: vars.template,
        list_view_decisions: vars.decisions,
        require_list_view_decisions: true,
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
    onError: (err: unknown, vars) => {
      // Situation changée depuis l'analyse : rien n'a été écrit, on repose les questions.
      if (isStalePlanRefusal(err)) {
        analyse.mutate({ template: vars.template, previous: vars })
        return
      }
      // Questions ouvertes : l'erreur s'affiche dans le dialogue, qui reste ouvert
      // avec les réponses déjà données.
      setError(formatApiError(err, t))
    },
  })

  const analyse = useMutation({
    mutationFn: (vars: { template: string; previous?: Previous }) =>
      api.post<TemplateImportResult>(url, { template: vars.template, dry_run: true }),
    onMutate: () => {
      setMessage(null)
      setError(null)
    },
    onSuccess: (result, { template, previous }) => {
      const plan = result.list_view_plan
      // Après un refus, le nouveau plan se montre toujours, même sans question :
      // l'utilisateur confirme sur ce qu'il voit, jamais sur l'analyse périmée.
      if (previous !== undefined || questionsOf(plan).length > 0) {
        ask(template, plan, previous)
      } else {
        apply.mutate({ template, decisions: {}, questions: [] })
      }
    },
    onError: (err: unknown) => {
      setPending(null)
      setError(formatApiError(err, t))
    },
  })

  const busy = analyse.isPending || apply.isPending

  return {
    pending,
    busy,
    message,
    error,
    start: (template) => analyse.mutate({ template }),
    confirm: (decisions) => {
      if (pending) {
        apply.mutate({ template: pending.template, decisions, questions: questionsOf(pending.plan) })
      }
    },
    cancel: () => {
      // Une requête partie ne se rappelle pas : on ne ferme pas sous elle.
      if (busy) return
      setPending(null)
      setError(null)
    },
    clearFeedback: () => {
      setMessage(null)
      setError(null)
    },
  }
}
