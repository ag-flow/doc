import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, waitFor, fireEvent } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import '../lib/i18n'

vi.mock('../lib/publicAddressApi', () => ({
  publicAddressApi: { get: vi.fn(), check: vi.fn(), set: vi.fn(), clear: vi.fn() },
}))

import { ApiError } from '../lib/api'
import { publicAddressApi, type PublicAddressOut } from '../lib/publicAddressApi'
import { PublicAddressAdmin } from '../pages/PublicAddressAdmin'

const mocked = vi.mocked(publicAddressApi)
const BROWSER = window.location.origin
const OTHER = 'https://autre.example'
const NONE: PublicAddressOut = {
  effective_url: null, origin: 'none', stored_url: null, after_clear: { url: null, origin: 'none' },
}

function stored(url: string): PublicAddressOut {
  return {
    effective_url: url, origin: 'interface', stored_url: url,
    after_clear: { url: 'https://deduite.example', origin: 'derived' },
  }
}

async function open(state: PublicAddressOut) {
  mocked.get.mockResolvedValue(state)
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(
    <QueryClientProvider client={qc}>
      <MemoryRouter><PublicAddressAdmin /></MemoryRouter>
    </QueryClientProvider>,
  )
  await screen.findByTestId('pa-url')
}

const field = () => screen.getByTestId<HTMLInputElement>('pa-url')
const type = (v: string) => fireEvent.change(field(), { target: { value: v } })
const click = (id: string) => fireEvent.click(screen.getByTestId(id))

describe('PublicAddressAdmin', () => {
  beforeEach(() => {
    vi.resetAllMocks()
    // Comme le serveur : rend la forme canonique, sans barre finale.
    mocked.check.mockImplementation((url) => Promise.resolve({ url: url.replace(/\/$/, '') }))
    mocked.set.mockImplementation((url) => Promise.resolve(stored(url)))
  })

  it('sans réglage, propose l’adresse du navigateur sans rien enregistrer', async () => {
    await open(NONE)
    expect(field().value).toBe(BROWSER)
    expect(screen.getByTestId('pa-origin')).toHaveTextContent('aucune')
    expect(screen.queryByTestId('pa-clear')).toBeNull()
    expect(mocked.set).not.toHaveBeenCalled()
  })

  it('enregistre sans confirmation l’adresse du navigateur, barre finale comprise', async () => {
    await open(NONE)
    type(`${BROWSER}/`)
    click('pa-save')
    expect(await screen.findByTestId('pa-message')).toHaveTextContent('Adresse enregistrée')
    expect(mocked.set).toHaveBeenCalledWith(BROWSER)
    expect(screen.queryByTestId('pa-confirm')).toBeNull()
    expect(screen.getByTestId('pa-effective')).toHaveTextContent(BROWSER)
    expect(screen.getByTestId('pa-origin')).toHaveTextContent('réglage de l\'interface')
  })

  it('demande confirmation pour une autre adresse ; Annuler n’écrit rien', async () => {
    await open(NONE)
    type(OTHER)
    click('pa-save')
    const dialog = await screen.findByTestId('pa-confirm')
    expect(dialog).toHaveTextContent(OTHER)
    expect(dialog).toHaveTextContent(BROWSER)
    fireEvent.click(screen.getByText('Annuler'))
    expect(screen.queryByTestId('pa-confirm')).toBeNull()
    expect(field().value).toBe(OTHER)
    expect(mocked.set).not.toHaveBeenCalled()

    click('pa-save')
    await screen.findByTestId('pa-confirm')
    click('pa-confirm-confirm')
    await waitFor(() => expect(screen.getByTestId('pa-effective')).toHaveTextContent(OTHER))
    expect(mocked.set).toHaveBeenCalledWith(OTHER)
  })

  it('affiche un refus nommé sous le champ, sans confirmation', async () => {
    await open(NONE)
    mocked.check.mockRejectedValue(new ApiError(422, { code: 'local', message: 'x' }, 'x'))
    type('http://localhost:8080')
    click('pa-save')
    expect(await screen.findByRole('alert')).toHaveTextContent('Une adresse locale')
    expect(screen.queryByTestId('pa-confirm')).toBeNull()
    expect(field().value).toBe('http://localhost:8080')
    expect(mocked.set).not.toHaveBeenCalled()
  })

  it('champ vide : Enregistrer est désactivé', async () => {
    await open(stored(OTHER))
    type('')
    expect(field().value).toBe('')
    expect(screen.getByTestId('pa-save')).toBeDisabled()
    click('pa-use-browser')
    expect(field().value).toBe(BROWSER)
    expect(mocked.set).not.toHaveBeenCalled()
  })

  it('Effacer montre l’adresse actuelle et la suivante, puis met la page à jour', async () => {
    mocked.clear.mockResolvedValue({
      ...NONE, effective_url: 'https://deduite.example', origin: 'derived',
    })
    await open(stored(OTHER))
    click('pa-clear')
    const dialog = screen.getByTestId('pa-clear-dialog')
    expect(dialog).toHaveTextContent(OTHER)
    expect(dialog).toHaveTextContent('https://deduite.example — déduite')
    fireEvent.click(screen.getByText('Annuler'))
    expect(mocked.clear).not.toHaveBeenCalled()

    click('pa-clear')
    click('pa-clear-dialog-confirm')
    await waitFor(() => expect(screen.getByTestId('pa-origin')).toHaveTextContent('déduite'))
    expect(screen.queryByTestId('pa-clear')).toBeNull()
  })

  it('PUBLIC_BASE_URL posé : lecture seule, sans action', async () => {
    await open({
      effective_url: 'https://env.example', origin: 'env', stored_url: null,
      after_clear: { url: 'https://env.example', origin: 'env' },
    })
    expect(field()).toBeDisabled()
    expect(field().value).toBe('https://env.example')
    expect(screen.getByText('Imposée par PUBLIC_BASE_URL (fichier .env).')).toBeInTheDocument()
    expect(screen.queryByTestId('pa-save')).toBeNull()
    expect(screen.queryByTestId('pa-clear')).toBeNull()
  })

  it('PUBLIC_BASE_URL posé : une valeur ignorée reste visible et effaçable', async () => {
    await open({
      effective_url: 'https://env.example', origin: 'env', stored_url: OTHER,
      after_clear: { url: 'https://env.example', origin: 'env' },
    })
    expect(screen.getByTestId<HTMLInputElement>('pa-stored').value).toBe(OTHER)
    expect(screen.getByText(/ignorée tant que/)).toBeInTheDocument()
    expect(screen.getByTestId('pa-clear')).toBeEnabled()
  })

  it('un enregistrement en échec garde la saisie et l’ancienne adresse', async () => {
    await open(stored(OTHER))
    mocked.set.mockRejectedValue(new Error('réseau coupé'))
    type(BROWSER)
    click('pa-save')
    expect(await screen.findByRole('alert')).toHaveTextContent('réseau coupé')
    expect(field().value).toBe(BROWSER)
    expect(screen.getByTestId('pa-effective')).toHaveTextContent(OTHER)
  })

  it('un effacement en échec le dit et ne change rien', async () => {
    mocked.clear.mockRejectedValue(new Error('réseau coupé'))
    await open(stored(OTHER))
    click('pa-clear')
    click('pa-clear-dialog-confirm')
    expect(await screen.findByTestId('pa-clear-dialog-error')).toHaveTextContent('réseau coupé')
    expect(screen.getByTestId('pa-effective')).toHaveTextContent(OTHER)
  })

  it('chargement en échec : Réessayer relance la lecture', async () => {
    mocked.get.mockRejectedValueOnce(new Error('boom')).mockResolvedValue(NONE)
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    render(
      <QueryClientProvider client={qc}>
        <MemoryRouter><PublicAddressAdmin /></MemoryRouter>
      </QueryClientProvider>,
    )
    fireEvent.click(await screen.findByTestId('pa-retry'))
    expect(await screen.findByTestId('pa-url')).toBeInTheDocument()
  })

  it('403 : dit que la page est réservée au superadmin', async () => {
    mocked.get.mockRejectedValue(new ApiError(403, null, 'Forbidden'))
    render(
      <QueryClientProvider client={new QueryClient()}>
        <MemoryRouter><PublicAddressAdmin /></MemoryRouter>
      </QueryClientProvider>,
    )
    expect(await screen.findByTestId('error-line')).toHaveTextContent('réservé aux superadmins')
  })
})
