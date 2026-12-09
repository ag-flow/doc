import type { BlockQueryBody, FilterClause, QueryOperator, SortKey } from './api'

/**
 * Sérialisation du QuerySpec dans l'URL : un tri et un filtrage doivent être
 * partageables et survivre au rechargement (DoD écran Documents).
 *
 * Forme compacte et lisible dans la barre d'adresse :
 *   ?sort=statut:asc,titre:desc
 *   &f=statut:in:en_cours|fait&f=poids:between:3|8
 *   &page=2&vue=liste&vl=<id d'une vue de liste>
 *
 * `:` sépare les parties d'une clause, `|` les valeurs multiples. Les deux sont
 * échappés dans les valeurs (`~c` / `~p`, `~` lui-même en `~t`) : un statut
 * nommé « a:b » ou un texte contenant un pipe ne doit pas casser le parsing.
 */

const ESCAPES: [string, string][] = [['~', '~t'], [':', '~c'], ['|', '~p'], [',', '~m']]

function esc(v: string): string {
  return ESCAPES.reduce((acc, [from, to]) => acc.split(from).join(to), v)
}

function unesc(v: string): string {
  // Inverse dans l'ordre inverse — `~t` en dernier, sinon il réintroduirait des `~`.
  return [...ESCAPES].reverse().reduce((acc, [from, to]) => acc.split(to).join(from), v)
}

const OPERATORS: QueryOperator[] = [
  'eq', 'contains', 'starts_with', 'lt', 'gt', 'between', 'before', 'after', 'in',
]

function clauseToParam(f: FilterClause): string {
  const values = f.values ?? (f.value !== undefined && f.value !== null ? [f.value] : [])
  return [esc(f.prop), f.op, values.map(esc).join('|')].join(':')
}

function paramToClause(raw: string): FilterClause | null {
  const parts = raw.split(':')
  if (parts.length < 3) return null
  const [prop, op] = parts
  if (!prop || !OPERATORS.includes(op as QueryOperator)) return null
  // La valeur peut contenir des ':' échappés, mais jamais bruts : on rejoint le reste.
  const values = parts.slice(2).join(':').split('|').filter((v) => v !== '').map(unesc)
  if (values.length === 0) return null
  const clause: FilterClause = { prop: unesc(prop), op: op as QueryOperator }
  if (op === 'in' || op === 'between') clause.values = values
  else clause.value = values[0]
  return clause
}

export interface UrlState {
  spec: Pick<BlockQueryBody, 'filters' | 'sort' | 'page' | 'type_slugs' | 'content_types'>
  /** Vue arbre (défaut) ou liste plate, en mode navigation. */
  treeMode: boolean
  /** Vue de liste affichée à la place de la table par défaut (`vl`) ; null : aucune. */
  listView: string | null
}

// Une vue de liste se désigne par l'id de son document. L'id finit dans un chemin
// d'API : une valeur qui n'en a pas la forme est écartée, comme tout paramètre
// illisible.
const UUID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i

/** Vrai si `value` a la forme d'un id de document (UUID). */
export function isDocumentId(value: string | null | undefined): value is string {
  return typeof value === 'string' && UUID_RE.test(value)
}

/** Params d'URL → état. Tout paramètre illisible est ignoré : une URL tronquée
 *  ou bricolée à la main dégrade vers l'état par défaut, elle ne casse pas. */
export function readUrlState(params: URLSearchParams): UrlState {
  const sort: SortKey[] = (params.get('sort') ?? '')
    .split(',')
    .filter(Boolean)
    .map((chunk) => {
      const [key, dir] = chunk.split(':')
      return key ? { key: unesc(key), dir: dir === 'desc' ? 'desc' : 'asc' } as SortKey : null
    })
    .filter((s): s is SortKey => s !== null)

  const filters = params.getAll('f')
    .map(paramToClause)
    .filter((c): c is FilterClause => c !== null)

  const page = Math.max(1, Number.parseInt(params.get('page') ?? '1', 10) || 1)

  // Le type d'objet n'est pas une propriété : il a son propre paramètre (`t`),
  // à l'image de `type_slugs` dans le QuerySpec.
  const typeSlugs = (params.get('t') ?? '').split('|').filter(Boolean).map(unesc)
  // Paramètre distinct de `t` : les deux axes se partagent et se rechargent
  // indépendamment.
  const contentTypes = (params.get('ct') ?? '').split('|').filter(Boolean).map(unesc)

  return {
    spec: {
      filters, sort, page,
      type_slugs: typeSlugs.length > 0 ? typeSlugs : null,
      content_types: contentTypes.length > 0 ? contentTypes : null,
    },
    treeMode: params.get('vue') !== 'liste',
    listView: isDocumentId(params.get('vl')) ? params.get('vl') : null,
  }
}

/** État → params d'URL. Les valeurs par défaut ne sont PAS écrites : l'URL d'un
 *  écran vierge reste nue. */
export function writeUrlState(state: UrlState): URLSearchParams {
  const params = new URLSearchParams()
  if (state.spec.sort.length > 0) {
    params.set('sort', state.spec.sort.map((s) => `${esc(s.key)}:${s.dir}`).join(','))
  }
  for (const f of state.spec.filters) params.append('f', clauseToParam(f))
  if (state.spec.type_slugs && state.spec.type_slugs.length > 0) {
    params.set('t', state.spec.type_slugs.map(esc).join('|'))
  }
  if (state.spec.content_types && state.spec.content_types.length > 0) {
    params.set('ct', state.spec.content_types.map(esc).join('|'))
  }
  if (state.spec.page > 1) params.set('page', String(state.spec.page))
  if (!state.treeMode) params.set('vue', 'liste')
  if (state.listView) params.set('vl', state.listView)
  return params
}
