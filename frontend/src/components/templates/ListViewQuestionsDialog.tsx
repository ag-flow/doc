import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { ConfirmDialog } from '../ConfirmDialog'
import {
  QUESTION_CHOICES,
  answerOf,
  buildDecisions,
  isQuestion,
  missingCount,
  questionsOf,
  withAnswer,
  type ListViewDecisions,
  type ListViewPlanItem,
  type ListViewQuestion,
} from '../../lib/listViewPlan'

interface Props {
  template: string
  /** Plan du dry_run : questions ET lignes d'information. */
  plan: ListViewPlanItem[]
  /** Réponses de départ — reprises d'une analyse périmée, jamais un défaut serveur. */
  initialAnswers?: ListViewDecisions
  /** La situation a changé depuis l'analyse précédente : le dire. */
  changed?: boolean
  pending: boolean
  error: string | null
  onConfirm: (decisions: ListViewDecisions) => void
  onCancel: () => void
}

/** Identifiant stable d'une ligne : `:` ne peut figurer dans aucun slug. */
const keyOf = (item: ListViewPlanItem) => `${item.block}:${item.view}`

/**
 * Questions de l'import d'un template, une par bloc × vue (ticket T5).
 *
 * Aucune réponse n'est présélectionnée — le `decision` du dry_run est le DÉFAUT
 * du serveur, pas un choix de l'utilisateur — et l'import reste bloqué tant
 * qu'une question n'a pas de réponse. Seules les réponses que l'utilisateur a
 * déjà données à la même question (`initialAnswers`, après une analyse périmée)
 * repartent cochées. Les réponses vivent ici, dans l'état du composant qui les
 * soumet, pas dans le parent : annuler les jette avec lui.
 */
export function ListViewQuestionsDialog({
  template, plan, initialAnswers = {}, changed = false, pending, error, onConfirm, onCancel,
}: Props) {
  const { t } = useTranslation()
  const [answers, setAnswers] = useState<ListViewDecisions>(initialAnswers)
  const questions = questionsOf(plan)
  const decisions = buildDecisions(questions, answers)
  const missing = missingCount(questions, answers)
  const infos = plan.filter((item) => !isQuestion(item))

  const reasons = (q: ListViewQuestion): string[] => {
    if (q.plan === 'ask_restore') return [t('tpl.viewPlan.deleted')]
    return [
      q.locally_modified ? t('tpl.viewPlan.locallyModified') : null,
      q.template_changed ? t('tpl.viewPlan.templateChanged') : null,
    ].filter((r): r is string => r !== null)
  }

  return (
    <ConfirmDialog
      testId="lv-questions-dialog"
      title={t('tpl.viewPlan.title', { template })}
      destructive={false}
      pending={pending}
      error={error}
      confirmLabel={t('tpl.viewPlan.confirm')}
      confirmTestId="lv-questions-confirm"
      confirmDisabled={decisions === null}
      onConfirm={() => { if (decisions !== null) onConfirm(decisions) }}
      onCancel={onCancel}
      message={
        <div className="max-h-[60vh] overflow-y-auto">
          {changed && (
            <p className="m-0 mb-2 font-[600] text-accent-2-700" role="status" data-testid="lv-questions-changed">
              {t('tpl.viewPlan.changed')}
            </p>
          )}
          <p className="m-0">{t(questions.length > 0 ? 'tpl.viewPlan.intro' : 'tpl.viewPlan.introNone')}</p>
          {questions.map((q) => (
            // Filet sur l'enveloppe, pas sur le fieldset : la légende viendrait s'y encastrer.
            <div key={keyOf(q)} className="mt-3 border-t border-[var(--color-divider)] pt-3">
              <fieldset className="m-0 border-0 p-0" data-testid={`lv-question-${keyOf(q)}`}>
                <legend className="p-0 font-[600]">
                  {t('tpl.viewPlan.question', { block: q.block, view: q.view })}
                </legend>
                {reasons(q).map((r) => (
                  <p key={r} className="m-0 text-[13px] text-ink/[0.6]">{r}</p>
                ))}
                <div className="mt-2 flex flex-wrap gap-x-5 gap-y-1">
                  {QUESTION_CHOICES[q.plan].map((choice) => (
                    <label key={choice} className="inline-flex cursor-pointer items-center gap-1.5">
                      <input
                        type="radio"
                        name={`lv-${keyOf(q)}`}
                        value={choice}
                        checked={answerOf(answers, q) === choice}
                        onChange={() => setAnswers((prev) => withAnswer(prev, q, choice))}
                        disabled={pending}
                        data-testid={`lv-answer-${keyOf(q)}:${choice}`}
                      />
                      {t(`tpl.viewPlan.choice.${choice}`)}
                    </label>
                  ))}
                </div>
              </fieldset>
            </div>
          ))}
          {infos.length > 0 && (
            <div className="mt-4 border-t border-[var(--color-divider)] pt-3">
              <p className="m-0 text-[11px] uppercase tracking-[0.09em] text-ink/[0.5]">
                {t('tpl.viewPlan.infoTitle')}
              </p>
              <ul className="m-0 mt-1 list-none p-0 text-[13px] text-ink/[0.7]">
                {infos.map((item) => (
                  <li key={keyOf(item)} data-testid={`lv-info-${keyOf(item)}`}>
                    {t('tpl.viewPlan.infoLine', {
                      block: item.block,
                      view: item.view,
                      status: t(`tpl.viewPlan.info.${item.plan}`),
                    })}
                  </li>
                ))}
              </ul>
            </div>
          )}
          <p className="m-0 mt-3 text-[13px] text-accent-2-700 empty:hidden" aria-live="polite">
            {missing > 0 ? t('tpl.viewPlan.missing', { count: missing }) : ''}
          </p>
        </div>
      }
    />
  )
}
