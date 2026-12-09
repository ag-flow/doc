import { describe, it, expect } from 'vitest'
import i18n from '../lib/i18n'
import { ApiError } from '../lib/api'
import { describeApiError, formatApiError } from '../lib/apiErrorText'

const t = i18n.t.bind(i18n)

/** ApiError telle que la construit `request` : message tiré du `detail`. */
function apiError(status: number, detail: unknown): ApiError {
  const message = typeof detail === 'string'
    ? detail
    : (detail as { message: string }).message
  return new ApiError(status, detail, message)
}

describe('describeApiError', () => {
  it('detail chaîne : le message seul', () => {
    expect(describeApiError(apiError(409, "template 'x' déjà installé"), 'repli')).toEqual({
      message: "template 'x' déjà installé", file: null, entry: null, issues: [], conflicts: [], blocks: [],
    })
  })

  it('vue absente ou invalide : message, fichier, problèmes', () => {
    const parts = describeApiError(apiError(422, {
      message: "vue 'backlog' invalide dans vues-demo.views/backlog.yaml — corrigez ce fichier : levels requis",
      file: 'vues-demo.views/backlog.yaml',
      issues: ['levels requis'],
    }), 'repli')
    expect(parts.file).toBe('vues-demo.views/backlog.yaml')
    expect(parts.issues).toEqual(['levels requis'])
  })

  it('archive refusée : l\'entrée fautive', () => {
    const parts = describeApiError(apiError(422, {
      message: "entrée en double dans l'archive", entry: 'agile-basic.views/backlog.yaml',
    }), 'repli')
    expect(parts.entry).toBe('agile-basic.views/backlog.yaml')
  })

  it('une entrée nulle (archive corrompue) n\'est pas un nom', () => {
    const parts = describeApiError(apiError(422, {
      message: 'archive .zip illisible ou corrompue : File is not a zip file', entry: null,
    }), 'repli')
    expect(parts.entry).toBeNull()
  })

  it('erreur sans detail (Error simple) : son message', () => {
    expect(describeApiError(new Error('réseau coupé'), 'repli').message).toBe('réseau coupé')
  })

  it('valeur qui n\'est pas une erreur : le repli', () => {
    expect(describeApiError({ foo: 1 }, 'repli').message).toBe('repli')
  })
})

describe('formatApiError', () => {
  it('décisions de vues refusées : chaque problème sur sa ligne', () => {
    const text = formatApiError(apiError(422, {
      message: 'décisions de vues refusées',
      issues: [
        "bloc 'epics', vue 'backlog' : 'restore' ne s'applique pas à ask_overwrite (attendu : keep ou overwrite)",
        "bloc 'docs', vue 'faq' : unchanged, aucune réponse attendue",
      ],
    }), t)
    expect(text).toBe([
      'décisions de vues refusées',
      "• bloc 'epics', vue 'backlog' : 'restore' ne s'applique pas à ask_overwrite (attendu : keep ou overwrite)",
      "• bloc 'docs', vue 'faq' : unchanged, aucune réponse attendue",
    ].join('\n'))
  })

  it('vue de liste invalide : chaque problème objet rendu « chemin : message »', () => {
    const text = formatApiError(apiError(422, {
      code: 'list_view_invalid',
      message: 'vue de liste invalide (2 erreur(s))',
      issues: [
        { path: 'columns.tache', code: 'unknown_property', message: "propriété inconnue : 'estimation'" },
        { code: 'x', message: 'sans chemin' },
        { path: 'levels', code: 'y' },
      ],
    }), t)
    expect(text).toBe([
      'vue de liste invalide (2 erreur(s))',
      "• columns.tache : propriété inconnue : 'estimation'",
      '• sans chemin',
    ].join('\n'))
  })

  it('vue invalide : le fichier à corriger est nommé', () => {
    const text = formatApiError(apiError(422, {
      message: "vue 'backlog' citée par list_views mais absente : agile-basic.views/backlog.yaml",
      file: 'agile-basic.views/backlog.yaml',
      issues: [],
    }), t)
    expect(text.split('\n')[1]).toBe('Fichier : agile-basic.views/backlog.yaml')
  })

  it('archive : l\'entrée est nommée', () => {
    const text = formatApiError(apiError(422, { message: 'lien symbolique refusé', entry: 'x.views/a.yaml' }), t)
    expect(text).toBe("lien symbolique refusé\nEntrée de l'archive : x.views/a.yaml")
  })

  it('conflits bloquants : chemin et détail', () => {
    const text = formatApiError(apiError(422, {
      message: 'conflits bloquants',
      conflicts: [{ path: 'epic.statut', detail: 'type changé (text → int)' }],
    }), t)
    expect(text).toBe('conflits bloquants\n• epic.statut : type changé (text → int)')
  })

  it('template utilisé : les blocs concernés', () => {
    const text = formatApiError(apiError(409, {
      message: 'template utilisé par 2 bloc(s)', blocks: ['ws-a / Backlog', 'ws-b / Docs'],
    }), t)
    expect(text).toBe('template utilisé par 2 bloc(s)\nBlocs concernés :\n• ws-a / Backlog\n• ws-b / Docs')
  })

  it('jamais « [object Object] », même sur un détail inattendu', () => {
    const text = formatApiError(apiError(422, {
      message: 'refus', issues: [{ loc: ['x'] }, 'lisible'], file: { nested: true },
    }), t)
    expect(text).not.toContain('[object Object]')
    expect(text).toBe('refus\n• lisible')
  })
})
