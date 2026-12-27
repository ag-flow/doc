import { useState, type ReactNode } from 'react'
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { publicAddressApi, type PublicAddressOut, type ResolvedAddress } from '../lib/publicAddressApi'
import { ApiError } from '../lib/api'
import { Button } from '../components/ui/button'
import { Input } from '../components/ui/input'
import { Field } from '../components/ui/field'
import { SectionHead } from '../components/SectionHead'
import { ConfirmDialog } from '../components/ConfirmDialog'
import { ErrorLine, TableSkeleton } from '../components/ui/states'

const QUERY_KEY = ['public-address']

function Page({ children }: { children: ReactNode }) {
  const { t } = useTranslation()
  return (
    <div className="mx-auto max-w-[1100px] px-6 pt-11 pb-24">
      <SectionHead kicker="Administration" title={t('publicAddress.title')} />
      {children}
    </div>
  )
}

/** Adresse publique de l'instance. Elle choisit où partent des liens qui portent
 *  des jetons : un changement vers une autre adresse que celle du navigateur, ou
 *  un effacement, se confirme toujours. */
export function PublicAddressAdmin() {
  const { t } = useTranslation()
  const { data, isLoading, error, refetch, isFetching } = useQuery<PublicAddressOut>({
    queryKey: QUERY_KEY,
    queryFn: () => publicAddressApi.get(),
    retry: false,
  })

  if (isLoading) return <Page><TableSkeleton rows={3} columns={2} /></Page>
  if (!data) {
    if ((error as ApiError | null)?.status === 403) {
      return <Page><ErrorLine message={t('publicAddress.forbidden')} /></Page>
    }
    return (
      <Page>
        <ErrorLine message={t('publicAddress.loadError')} />
        <Button variant="secondary" onClick={() => void refetch()} disabled={isFetching}
          data-testid="pa-retry">
          {t('publicAddress.retry')}
        </Button>
      </Page>
    )
  }
  return (
    <Page>
      <p className="mb-8 max-w-[96ch] text-[16px] leading-[1.6] text-ink/[0.68]">
        {t('publicAddress.subtitle')}
      </p>
      <CurrentAddress data={data} />
      {data.origin === 'env' ? <ImposedAddress data={data} /> : <AddressForm data={data} />}
    </Page>
  )
}

function CurrentAddress({ data }: { data: PublicAddressOut }) {
  const { t } = useTranslation()
  return (
    <dl className="mb-8 max-w-[640px] border-l-2 border-[var(--color-divider)] pl-4 text-[14px]">
      <dt className="text-ink/[0.55]">{t('publicAddress.effective')}</dt>
      <dd className="m-0 mb-2 break-all font-[600]" data-testid="pa-effective">
        {data.effective_url ?? t('publicAddress.none')}
      </dd>
      <dt className="text-ink/[0.55]">{t('publicAddress.origin')}</dt>
      <dd className="m-0" data-testid="pa-origin">{t(`publicAddress.origins.${data.origin}`)}</dd>
    </dl>
  )
}

/** PUBLIC_BASE_URL est posé : rien à saisir, mais une valeur enregistrée reste
 *  visible et effaçable, sinon elle ressurgirait le jour où il serait retiré. */
function ImposedAddress({ data }: { data: PublicAddressOut }) {
  const { t } = useTranslation()
  return (
    <section className="max-w-[640px] space-y-5">
      <Field label={t('publicAddress.field')} hint={t('publicAddress.imposed')} htmlFor="pa-url">
        <Input id="pa-url" value={data.effective_url ?? ''} readOnly disabled data-testid="pa-url" />
      </Field>
      {data.stored_url && (
        <>
          <Field label={t('publicAddress.stored')} hint={t('publicAddress.ignored')}
            htmlFor="pa-stored">
            <Input id="pa-stored" value={data.stored_url} readOnly disabled
              data-testid="pa-stored" />
          </Field>
          <ClearAddress data={data} stored={data.stored_url} onCleared={() => {}} />
        </>
      )}
    </section>
  )
}

function AddressForm({ data }: { data: PublicAddressOut }) {
  const { t, i18n } = useTranslation()
  const queryClient = useQueryClient()
  const browserUrl = window.location.origin
  // null = pas de saisie en cours : la valeur affichée se dérive au rendu, une
  // réponse tardive ne peut donc pas écraser ce que l'utilisateur tape.
  const [draft, setDraft] = useState<string | null>(null)
  const [toConfirm, setToConfirm] = useState<string | null>(null)
  const [message, setMessage] = useState<string | null>(null)
  const value = draft ?? data.stored_url ?? browserUrl

  const save = useMutation({
    mutationFn: (url: string) => publicAddressApi.set(url),
    onSuccess: (updated) => {
      queryClient.setQueryData(QUERY_KEY, updated)
      setDraft(null)
      setToConfirm(null)
      setMessage(t('publicAddress.saved'))
    },
  })
  // Le serveur valide AVANT toute confirmation, et rend la forme canonique :
  // c'est elle que l'on compare à l'adresse du navigateur et que l'on montre.
  const check = useMutation({
    mutationFn: (url: string) => publicAddressApi.check(url),
    onSuccess: ({ url }) => {
      if (url === browserUrl) save.mutate(url)
      else setToConfirm(url)
    },
  })

  function edit(next: string) {
    setDraft(next)
    setMessage(null)
    check.reset()
    save.reset()
  }

  function submit() {
    // Fige la saisie : un échec la laisse telle quelle dans le champ.
    setDraft(value)
    setMessage(null)
    save.reset()
    check.mutate(value)
  }

  function errorText(err: Error | null): string | null {
    if (!err) return null
    const code = (err as ApiError).detail as { code?: string } | null
    const key = `publicAddress.errors.${code?.code ?? ''}`
    if (code?.code && i18n.exists(key)) return t(key)
    return t('publicAddress.saveError', { message: err.message })
  }

  const pending = check.isPending || save.isPending
  const error = errorText(check.error ?? save.error)

  return (
    <section className="max-w-[640px] space-y-5">
      <Field label={t('publicAddress.field')} hint={t('publicAddress.hint')}
        error={toConfirm === null ? error : null} htmlFor="pa-url">
        <Input
          id="pa-url"
          value={value}
          onChange={(e) => edit(e.target.value)}
          placeholder="https://docflow.example.org"
          disabled={pending}
          data-testid="pa-url"
        />
      </Field>
      <Button variant="secondary" onClick={() => edit(browserUrl)} disabled={pending}
        data-testid="pa-use-browser">
        {t('publicAddress.useBrowser')}
      </Button>

      <div aria-live="polite" className="empty:hidden">
        {message && (
          <p className="m-0 text-[14px] text-accent-700" data-testid="pa-message">{message}</p>
        )}
      </div>

      <div className="flex items-center gap-3 pt-2">
        <Button onClick={submit} disabled={pending || value === ''} data-testid="pa-save">
          {pending ? t('common.loading') : t('common.save')}
        </Button>
        {data.stored_url && (
          <ClearAddress
            data={data}
            stored={data.stored_url}
            onCleared={() => {
              setDraft(null)
              check.reset()
              save.reset()
              setMessage(t('publicAddress.cleared'))
            }}
          />
        )}
      </div>

      {toConfirm !== null && (
        <ConfirmDialog
          testId="pa-confirm"
          title={t('publicAddress.confirmTitle')}
          message={(
            <Comparison rows={[
              [t('publicAddress.confirmNew'), toConfirm],
              [t('publicAddress.confirmBrowser'), browserUrl],
            ]} warning={t('publicAddress.confirmWarning')} />
          )}
          confirmLabel={t('publicAddress.confirmSave')}
          destructive={false}
          pending={save.isPending}
          error={errorText(save.error)}
          onConfirm={() => save.mutate(toConfirm)}
          onCancel={() => { setToConfirm(null); save.reset() }}
        />
      )}
    </section>
  )
}

function ClearAddress({ data, stored, onCleared }: {
  data: PublicAddressOut
  stored: string
  onCleared: () => void
}) {
  const { t } = useTranslation()
  const queryClient = useQueryClient()
  const [open, setOpen] = useState(false)
  const clear = useMutation({
    mutationFn: () => publicAddressApi.clear(),
    onSuccess: (updated) => {
      queryClient.setQueryData(QUERY_KEY, updated)
      setOpen(false)
      onCleared()
    },
  })

  function describe({ url, origin }: ResolvedAddress): string {
    const label = t(`publicAddress.origins.${origin}`)
    return url ? `${url} — ${label}` : label
  }

  return (
    <>
      <Button variant="secondary" onClick={() => setOpen(true)} data-testid="pa-clear">
        {t('publicAddress.clear')}
      </Button>
      {open && (
        <ConfirmDialog
          testId="pa-clear-dialog"
          title={t('publicAddress.clearTitle')}
          message={(
            <Comparison rows={[
              [t('publicAddress.clearCurrent'), stored],
              [t('publicAddress.clearNext'), describe(data.after_clear)],
            ]} />
          )}
          confirmLabel={t('publicAddress.clearConfirm')}
          pending={clear.isPending}
          error={clear.error
            ? t('publicAddress.saveError', { message: clear.error.message })
            : null}
          onConfirm={() => clear.mutate()}
          onCancel={() => { setOpen(false); clear.reset() }}
        />
      )}
    </>
  )
}

function Comparison({ rows, warning }: { rows: [string, string][]; warning?: string }) {
  return (
    <>
      <dl className="m-0 space-y-2">
        {rows.map(([label, url]) => (
          <div key={label}>
            <dt className="text-[12px] text-ink/[0.55]">{label}</dt>
            <dd className="m-0 break-all font-[600]">{url}</dd>
          </div>
        ))}
      </dl>
      {warning && <p className="m-0 mt-3">{warning}</p>}
    </>
  )
}
