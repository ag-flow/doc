import { describe, it, expect, vi, afterEach } from 'vitest'
import { templatesApi, type TemplateInfo } from '../lib/api'
import { filenameFromDisposition, templateFileName, TEMPLATE_UPLOAD_ACCEPT } from '../lib/templateFiles'

const TPL: TemplateInfo = {
  template: 'agile-basic', label: 'Projet agile', version: 6, path: 'agile-basic.yaml',
  concrete_types: 9, type_slugs: ['epic'], blocks_count: 0, list_views: ['backlog'],
}

describe('filenameFromDisposition', () => {
  it('lit le nom entre guillemets posé par le serveur', () => {
    expect(filenameFromDisposition('attachment; filename="agile-basic.zip"')).toBe('agile-basic.zip')
  })

  it('lit un nom sans guillemets', () => {
    expect(filenameFromDisposition('attachment; filename=kanban.yaml')).toBe('kanban.yaml')
  })

  it('préfère la forme encodée filename*', () => {
    expect(filenameFromDisposition(
      "attachment; filename=\"x.zip\"; filename*=UTF-8''proj%C3%A9t.zip",
    )).toBe('projét.zip')
  })

  it('en-tête absent ou sans nom : null', () => {
    expect(filenameFromDisposition(null)).toBeNull()
    expect(filenameFromDisposition('attachment')).toBeNull()
  })
})

describe('templateFileName', () => {
  it('le nom du serveur fait foi', () => {
    expect(templateFileName(TPL, 'attachment; filename="agile-basic.zip"')).toBe('agile-basic.zip')
  })

  it('sans en-tête : .zip si le template cite des vues', () => {
    expect(templateFileName(TPL, null)).toBe('agile-basic.zip')
  })

  it('sans en-tête : .yaml si le template ne cite aucune vue', () => {
    expect(templateFileName({ ...TPL, template: 'kanban', list_views: [] }, null)).toBe('kanban.yaml')
  })
})

describe('TEMPLATE_UPLOAD_ACCEPT', () => {
  it('accepte .yaml, .yml et .zip', () => {
    const accepted = TEMPLATE_UPLOAD_ACCEPT.split(',')
    expect(accepted).toEqual(expect.arrayContaining(['.yaml', '.yml', '.zip']))
  })
})

describe('templatesApi — fichiers', () => {
  afterEach(() => vi.unstubAllGlobals())

  it('envoi : POST multipart sur /templates/upload, champ « file »', async () => {
    const out = { ...TPL, warnings: [] }
    const fetchMock = vi.fn().mockResolvedValue({
      ok: true, status: 201, statusText: 'Created', json: () => Promise.resolve(out),
    })
    vi.stubGlobal('fetch', fetchMock)
    const file = new File(['PK'], 'agile-basic.zip', { type: 'application/zip' })

    await expect(templatesApi.upload(file)).resolves.toEqual(out)
    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit]
    expect(url).toBe('/api/templates/upload')
    expect(init.method).toBe('POST')
    expect((init.body as FormData).get('file')).toBe(file)
    // La boundary multipart est posée par le navigateur : aucun Content-Type manuel.
    expect((init.headers as Record<string, string>)['Content-Type']).toBeUndefined()
  })

  it('téléchargement : le fichier et l\'en-tête Content-Disposition', async () => {
    const blob = new Blob(['PK'], { type: 'application/zip' })
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue({
      ok: true, status: 200, statusText: 'OK',
      headers: new Headers({ 'Content-Disposition': 'attachment; filename="agile-basic.zip"' }),
      blob: () => Promise.resolve(blob),
    }))
    const res = await templatesApi.download('agile-basic')
    expect(res.blob).toBe(blob)
    expect(res.disposition).toBe('attachment; filename="agile-basic.zip"')
    expect(vi.mocked(fetch).mock.calls[0][0]).toBe('/api/templates/agile-basic/download')
  })

  it('téléchargement refusé : le détail objet est porté par l\'erreur', async () => {
    const detail = { message: "vue 'backlog' citée par list_views mais absente", file: 'agile-basic.views/backlog.yaml', issues: [] }
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue({
      ok: false, status: 422, statusText: 'Unprocessable Entity',
      json: () => Promise.resolve({ detail }),
    }))
    await expect(templatesApi.download('agile-basic')).rejects.toMatchObject({ status: 422, detail })
  })

  it('l\'éditeur YAML n\'envoie pas « views » : les fichiers de vues sont gardés', async () => {
    const fetchMock = vi.fn().mockResolvedValue({
      ok: true, status: 200, statusText: 'OK', json: () => Promise.resolve(TPL),
    })
    vi.stubGlobal('fetch', fetchMock)
    await templatesApi.saveYaml('agile-basic', 'template: agile-basic\n')
    const init = fetchMock.mock.calls[0][1] as RequestInit
    expect(init.method).toBe('PUT')
    expect(JSON.parse(init.body as string)).toEqual({ yaml_content: 'template: agile-basic\n' })
  })
})
