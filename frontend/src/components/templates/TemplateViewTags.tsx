/** Vues de liste qu'un template cite (`TemplateInfo.list_views`), en étiquettes.
 *  Rien n'est rendu pour un template sans vue : l'absence n'a rien à signaler. */
export function TemplateViewTags({ views, label, testId }: {
  views: string[]
  /** Libellé devant les étiquettes, là où aucun en-tête de colonne ne le porte. */
  label?: string
  testId?: string
}) {
  if (views.length === 0) return null
  return (
    <span className="flex flex-wrap items-center gap-1.5" data-testid={testId}>
      {label && <span className="text-[12px] text-ink/[0.55]">{label}</span>}
      {views.map((view) => (
        <span key={view} className="tag tag-outline text-[10px]">{view}</span>
      ))}
    </span>
  )
}
