import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent } from '@testing-library/react'
import '../lib/i18n'
import { ToastProvider } from '../components/Toast'
import { CopyReferenceButton } from '../components/CopyReferenceButton'

const PATH = '/ws/ws/blocs/b1/documents/d1'
const writeText = vi.fn()

function renderButton() {
  render(
    <ToastProvider>
      <CopyReferenceButton docId="d1" title="Lot 1" path={PATH} />
    </ToastProvider>,
  )
  return screen.getByRole('button', { name: 'Copier la référence de « Lot 1 »' })
}

beforeEach(() => {
  vi.clearAllMocks()
  writeText.mockResolvedValue(undefined)
  Object.assign(navigator, { clipboard: { writeText } })
})

describe('CopyReferenceButton', () => {
  it('copie le titre et le lien complet, et le confirme', async () => {
    fireEvent.click(renderButton())
    expect(await screen.findByText('Référence copiée')).toBeInTheDocument()
    expect(writeText).toHaveBeenCalledWith(`Lot 1 — ${window.location.origin}${PATH}`)
  })

  it('copie refusée par le navigateur : le dit, sans annoncer de succès', async () => {
    writeText.mockRejectedValue(new Error('refusé'))
    fireEvent.click(renderButton())
    expect(await screen.findByText(/n'a pas pu être copiée/)).toBeInTheDocument()
    expect(screen.queryByText('Référence copiée')).not.toBeInTheDocument()
  })

  it('presse-papier absent (page hors HTTPS) : le dit aussi', async () => {
    Object.assign(navigator, { clipboard: undefined })
    fireEvent.click(renderButton())
    expect(await screen.findByText(/n'a pas pu être copiée/)).toBeInTheDocument()
  })
})
