/**
 * Vocabulaire d'un type de contenu, lu depuis le schéma STOCKÉ (F11 — Task 8).
 *
 * La surface `table-schema` ne câble plus ses 13 types ni ses 4 cardinalités :
 * elle les lit dans le content schema servi par le backend
 * (`GET /content-schemas/{type}`). Le jour où un admin fait évoluer ce schéma,
 * l'UI suit sans toucher au front.
 *
 * **Fail-soft** : tant que la requête n'a pas répondu — ou si elle échoue — on
 * sert le vocabulaire de repli câblé ici. L'éditeur reste utilisable hors ligne
 * ou si l'endpoint est indisponible ; il n'affiche jamais une liste vide.
 */

import { useMemo } from 'react'
import { useQuery } from '@tanstack/react-query'
import { contentSchemasApi, type ContentSchemaOut } from '../../lib/api'

export interface SchemaVocab {
  /** Types LOGIQUES de champ (ordre du schéma). */
  fieldTypes: readonly string[]
  /** Cardinalités de relation (ordre du schéma). */
  cardinalities: readonly string[]
}

/** Repli câblé — miroir du seed backend, servi tant que le schéma n'est pas chargé. */
export const FALLBACK_VOCAB: SchemaVocab = {
  fieldTypes: [
    'string', 'text', 'integer', 'number', 'boolean',
    'date', 'time', 'datetime', 'duration', 'uuid', 'object', 'array', 'any',
  ],
  cardinalities: ['one-to-one', 'one-to-many', 'many-to-one', 'many-to-many'],
}

/** Enum de `properties.<entryKey>.items.properties.<prop>`, ou null si absent/malformé. */
function enumAt(jsonSchema: Record<string, unknown>, entryKey: string, prop: string): string[] | null {
  const props = asRecord(jsonSchema.properties)
  const items = asRecord(props?.[entryKey])?.items
  const propSchema = asRecord(asRecord(items)?.properties)?.[prop]
  const values = asRecord(propSchema)?.enum
  if (Array.isArray(values) && values.every((v) => typeof v === 'string')) {
    return values as string[]
  }
  return null
}

function asRecord(value: unknown): Record<string, unknown> | undefined {
  return typeof value === 'object' && value !== null ? (value as Record<string, unknown>) : undefined
}

/** Extrait le vocabulaire d'un content schema ; retombe sur le repli si une pièce manque. */
export function vocabFromSchema(schema: ContentSchemaOut | undefined): SchemaVocab {
  if (!schema) return FALLBACK_VOCAB
  return {
    fieldTypes: enumAt(schema.json_schema, 'fields', 'type') ?? FALLBACK_VOCAB.fieldTypes,
    cardinalities:
      enumAt(schema.json_schema, 'docflow.relations', 'cardinality') ?? FALLBACK_VOCAB.cardinalities,
  }
}

/** Vocabulaire du type de contenu, lu du backend (repli câblé en attendant/échec). */
export function useContentSchemaVocab(contentType: string): SchemaVocab {
  const { data } = useQuery({
    queryKey: ['content-schema', contentType],
    queryFn: () => contentSchemasApi.get(contentType),
    // Le schéma change rarement : inutile de le refetcher pendant l'édition.
    staleTime: Infinity,
    retry: false,
  })
  return useMemo(() => vocabFromSchema(data), [data])
}
