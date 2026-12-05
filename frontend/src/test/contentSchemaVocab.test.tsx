import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, waitFor, within } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'

vi.mock('../lib/api', async () => {
  const actual = await vi.importActual<typeof import('../lib/api')>('../lib/api')
  return { ...actual, contentSchemasApi: { get: vi.fn() } }
})

import { contentSchemasApi, type ContentSchemaOut } from '../lib/api'
import { EntityView } from '../components/mld/TableSchemaSurface'
import { vocabFromSchema, FALLBACK_VOCAB } from '../components/mld/useContentSchemaVocab'

/** Content schema stocké dont l'enum de type est RESTREINT à deux valeurs. */
function storedSchema(fieldTypes: string[]): ContentSchemaOut {
  return {
    content_type: 'table-schema',
    draft: '2020-12',
    json_schema: {
      type: 'object',
      properties: {
        fields: {
          type: 'array',
          items: { type: 'object', properties: { type: { type: 'string', enum: fieldTypes } } },
        },
      },
    },
  }
}

function renderSurface() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={qc}>
      <EntityView
        schema={{ name: 't', fields: [{ name: 'a', type: 'string' }] }}
        onChange={vi.fn()}
      />
    </QueryClientProvider>,
  )
}

beforeEach(() => {
  vi.clearAllMocks()
})

describe('vocabFromSchema', () => {
  it('extrait les types de champ du schéma stocké', () => {
    expect(vocabFromSchema(storedSchema(['string', 'uuid'])).fieldTypes).toEqual(['string', 'uuid'])
  })

  it('un type retiré du schéma ne figure plus dans le vocabulaire', () => {
    expect(vocabFromSchema(storedSchema(['string'])).fieldTypes).not.toContain('boolean')
  })

  it('retombe sur le vocabulaire câblé quand le schéma est absent', () => {
    expect(vocabFromSchema(undefined)).toBe(FALLBACK_VOCAB)
  })
})

describe('TableSchemaSurface — vocabulaire lu du backend', () => {
  it('rend les options de type depuis le schéma stocké, un type retiré disparaît', async () => {
    vi.mocked(contentSchemasApi.get).mockResolvedValue(storedSchema(['string', 'uuid']))
    renderSurface()

    const select = screen.getByLabelText('mld.fieldType')
    // Le schéma restreint n'a que string/uuid : les autres types disparaissent.
    await waitFor(() =>
      expect(within(select).queryByRole('option', { name: 'boolean' })).toBeNull(),
    )
    expect(within(select).getByRole('option', { name: 'uuid' })).toBeInTheDocument()
    expect(within(select).getByRole('option', { name: 'string' })).toBeInTheDocument()
  })
})
