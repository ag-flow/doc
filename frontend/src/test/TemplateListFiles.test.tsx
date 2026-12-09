import { render, screen, waitFor, fireEvent, within } from '@testing-library/react'
import { vi, describe, it, expect, beforeEach, afterEach } from 'vitest'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router-dom'
import '../lib/i18n'
import TemplateList from '../pages/TemplateList'
import { api, ApiError, clearToken, galleryApi, setToken, templatesApi, type TemplateInfo } from '../lib/api'

vi.mock('../lib/api', async () => {
  const actual = await vi.importActual<typeof import('../lib/api')>('../lib/api')
  return {
    ...actual,
    api: { get: vi.fn(), post: vi.fn(), patch: vi.fn(), delete: vi.fn() },
    templatesApi: {
      getYaml: vi.fn(), saveYaml: vi.fn(), exportBlob: vi.fn(), delete: vi.fn(),
      upload: vi.fn(), download: vi.fn(),
    },
    galleryApi: {
      listSources: vi.fn(), addSource: vi.fn(), deleteSource: vi.fn(),
      list: vi.fn(), pull: vi.fn(), pullDiff: vi.fn(),
    },
  }
})

/** `GET /templates` : `list_views` est toujours présent (vide sans vue). */
const AGILE: TemplateInfo = {
  template: 'agile-basic', label: 'Projet agile', version: 6, path: 'agile-basic.yaml',
  concrete_types: 9, type_slugs: ['epic', 'feature'], blocks_count: 0, list_views: ['backlog', 'bugs'],
}
const KANBAN: TemplateInfo = {
  template: 'kanban', label: 'Kanban', version: 1, path: 'kanban.yaml',
  concrete_types: 1, type_slugs: ['carte'], blocks_count: 0, list_views: [],
}

function renderPage() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter><TemplateList /></MemoryRouter>
    </QueryClientProvider>,
  )
}

function chooseFile(file: File) {
  fireEvent.change(screen.getByTestId('tpl-import-input'), { target: { files: [file] } })
}

let clickSpy: ReturnType<typeof vi.spyOn>
let downloadedAs: string[]

beforeEach(() => {
  vi.clearAllMocks()
  setToken(true) // gestes d'écriture : réservés aux admins
  vi.mocked(api.get).mockResolvedValue([AGILE, KANBAN])
  vi.mocked(galleryApi.listSources).mockResolvedValue([])
  downloadedAs = []
  vi.stubGlobal('URL', { createObjectURL: vi.fn().mockReturnValue('blob:x'), revokeObjectURL: vi.fn() })
  clickSpy = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function (this: HTMLAnchorElement) {
    downloadedAs.push(this.download)
  })
})

afterEach(() => {
  clearToken()
  clickSpy.mockRestore()
  vi.unstubAllGlobals()
})

describe('TemplateList — vues citées', () => {
  it('la liste montre les vues de liste que chaque template cite', async () => {
    renderPage()
    const views = await screen.findByTestId('tpl-views-agile-basic')
    expect(views).toHaveTextContent('backlog')
    expect(views).toHaveTextContent('bugs')
    expect(screen.queryByTestId('tpl-views-kanban')).not.toBeInTheDocument()
  })
})

describe('TemplateList — envoi de fichier', () => {
  it('le sélecteur accepte .yaml, .yml et .zip', async () => {
    renderPage()
    await screen.findByTestId('tpl-card-agile-basic')
    const accept = screen.getByTestId('tpl-import-input').getAttribute('accept') ?? ''
    expect(accept.split(',')).toEqual(expect.arrayContaining(['.yaml', '.yml', '.zip']))
  })

  it('un .zip part en multipart, et ses avertissements s\'affichent', async () => {
    vi.mocked(templatesApi.upload).mockResolvedValue({
      ...AGILE, template: 'vues-demo', label: 'Vues de démonstration',
      warnings: ['vues-demo.views/brouillon.yaml : vue non citée par list_views, ignorée'],
    })
    renderPage()
    await screen.findByTestId('tpl-card-agile-basic')
    const zip = new File(['PK'], 'vues-demo.zip', { type: 'application/zip' })
    chooseFile(zip)

    await waitFor(() => expect(templatesApi.upload).toHaveBeenCalledWith(zip))
    const notice = await screen.findByTestId('tpl-upload-notice')
    expect(notice).toHaveTextContent('« vues-demo » installé (v6)')
    expect(within(notice).getByTestId('tpl-upload-warnings'))
      .toHaveTextContent('vues-demo.views/brouillon.yaml : vue non citée par list_views, ignorée')
  })

  it('un .yaml part par la même route, sans avertissement affiché s\'il n\'y en a pas', async () => {
    vi.mocked(templatesApi.upload).mockResolvedValue({ ...KANBAN, template: 'scrum', warnings: [] })
    renderPage()
    await screen.findByTestId('tpl-card-agile-basic')
    const yaml = new File(['template: scrum\n'], 'scrum.yaml', { type: 'application/x-yaml' })
    chooseFile(yaml)

    await waitFor(() => expect(templatesApi.upload).toHaveBeenCalledWith(yaml))
    expect(await screen.findByTestId('tpl-upload-notice')).toHaveTextContent('« scrum » installé')
    expect(screen.queryByTestId('tpl-upload-warnings')).not.toBeInTheDocument()
  })

  it('une archive refusée nomme l\'entrée fautive', async () => {
    vi.mocked(templatesApi.upload).mockRejectedValue(new ApiError(422,
      { message: 'lien symbolique refusé', entry: 'vues-demo.views/backlog.yaml' }, 'lien symbolique refusé'))
    renderPage()
    await screen.findByTestId('tpl-card-agile-basic')
    chooseFile(new File(['PK'], 'vues-demo.zip'))

    const error = await screen.findByTestId('tpl-import-error')
    expect(error).toHaveTextContent("Entrée de l'archive : vues-demo.views/backlog.yaml")
    expect(error).not.toHaveTextContent('[object Object]')
  })
})

describe('TemplateList — téléchargement', () => {
  it('récupère le fichier par un appel authentifié, sous le nom donné par le serveur', async () => {
    vi.mocked(templatesApi.download).mockResolvedValue({
      blob: new Blob(['PK'], { type: 'application/zip' }),
      disposition: 'attachment; filename="agile-basic.zip"',
    })
    renderPage()
    fireEvent.click(await screen.findByTestId('download-btn-agile-basic'))
    await waitFor(() => expect(templatesApi.download).toHaveBeenCalledWith('agile-basic'))
    await waitFor(() => expect(downloadedAs).toEqual(['agile-basic.zip']))
  })

  it('sans nom du serveur : .yaml pour un template sans vue', async () => {
    vi.mocked(templatesApi.download).mockResolvedValue({
      blob: new Blob(['template: kanban\n'], { type: 'application/yaml' }), disposition: null,
    })
    renderPage()
    fireEvent.click(await screen.findByTestId('download-btn-kanban'))
    await waitFor(() => expect(downloadedAs).toEqual(['kanban.yaml']))
  })

  it('un téléchargement refusé est affiché, pas avalé', async () => {
    vi.mocked(templatesApi.download).mockRejectedValue(new ApiError(422, {
      message: "vue 'bugs' citée par list_views mais absente : agile-basic.views/bugs.yaml",
      file: 'agile-basic.views/bugs.yaml', issues: [],
    }, "vue 'bugs' citée par list_views mais absente : agile-basic.views/bugs.yaml"))
    renderPage()
    fireEvent.click(await screen.findByTestId('download-btn-agile-basic'))
    expect(await screen.findByTestId('tpl-import-error')).toHaveTextContent('Fichier : agile-basic.views/bugs.yaml')
  })
})

describe('TemplateList — édition YAML', () => {
  it('un refus objet à l\'enregistrement s\'affiche lisiblement', async () => {
    vi.mocked(templatesApi.getYaml).mockResolvedValue('template: agile-basic\n')
    vi.mocked(templatesApi.saveYaml).mockRejectedValue(new ApiError(422, {
      message: "vue 'roadmap' citée par list_views mais absente : agile-basic.views/roadmap.yaml",
      file: 'agile-basic.views/roadmap.yaml', issues: [],
    }, "vue 'roadmap' citée par list_views mais absente : agile-basic.views/roadmap.yaml"))
    renderPage()
    fireEvent.click(await screen.findByTestId('edit-btn-agile-basic'))
    await waitFor(() => expect(screen.getByTestId('edit-save-btn')).not.toBeDisabled())
    fireEvent.click(screen.getByTestId('edit-save-btn'))
    // Seuls le slug et le texte partent : `views` absent, les fichiers de vues restent.
    await waitFor(() => expect(templatesApi.saveYaml).toHaveBeenCalledWith('agile-basic', expect.any(String)))
    expect(vi.mocked(templatesApi.saveYaml).mock.calls[0]).toHaveLength(2)
    expect(await screen.findByTestId('edit-error')).toHaveTextContent('Fichier : agile-basic.views/roadmap.yaml')
  })
})

describe('TemplateList — diff de galerie', () => {
  beforeEach(() => {
    vi.mocked(galleryApi.listSources).mockResolvedValue([
      { id: 's1', label: 'Galerie yoops', url: 'https://raw.example/tpl', builtin: false },
    ])
    vi.mocked(galleryApi.list).mockResolvedValue([{
      template: 'agile-basic', label: 'Projet agile', version: 7,
      type_slugs: ['epic'], concrete_types: 1, installed: true, update_available: true,
    }])
  })

  it('montre les vues ajoutées, modifiées et retirées', async () => {
    vi.mocked(galleryApi.pullDiff).mockResolvedValue({
      template: 'agile-basic', installed_version: 6, remote_version: 7,
      new_types: [], new_properties: [],
      new_views: ['roadmap'], changed_views: ['backlog'], removed_views: ['bugs'],
    })
    renderPage()
    fireEvent.click(await screen.findByTestId('gallery-install-agile-basic'))
    const dialog = await screen.findByTestId('update-diff-dialog')
    expect(within(dialog).getByTestId('diff-new-views')).toHaveTextContent('roadmap')
    expect(within(dialog).getByTestId('diff-changed-views')).toHaveTextContent('backlog')
    expect(within(dialog).getByTestId('diff-removed-views')).toHaveTextContent('bugs')
    // Seules les vues changent : ce n'est pas « aucun changement ».
    expect(dialog).not.toHaveTextContent('Aucun changement')
  })

  it('« aucun changement » seulement quand ni types, ni propriétés, ni vues ne changent', async () => {
    vi.mocked(galleryApi.pullDiff).mockResolvedValue({
      template: 'agile-basic', installed_version: 6, remote_version: 7,
      new_types: [], new_properties: [], new_views: [], changed_views: [], removed_views: [],
    })
    renderPage()
    fireEvent.click(await screen.findByTestId('gallery-install-agile-basic'))
    expect(await screen.findByTestId('update-diff-dialog')).toHaveTextContent('Aucun changement')
  })
})
