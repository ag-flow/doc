import { api } from './api'

/** D'où vient l'adresse utilisée : `.env`, réglage de l'interface, déduite des
 *  requêtes passées par le proxy (non garantie), ou aucune. */
export type AddressOrigin = 'env' | 'interface' | 'derived' | 'none'

export interface ResolvedAddress {
  url: string | null
  origin: AddressOrigin
}

export interface PublicAddressOut {
  effective_url: string | null
  origin: AddressOrigin
  /** Valeur en base, même ignorée parce que PUBLIC_BASE_URL est posé. */
  stored_url: string | null
  /** Ce qui serait utilisé après un effacement. */
  after_clear: ResolvedAddress
}

const PATH = '/admin/public-address'

export const publicAddressApi = {
  get: () => api.get<PublicAddressOut>(PATH),
  /** Valide sans rien écrire ; rend la forme canonique de l'adresse. */
  check: (url: string) => api.post<{ url: string }>(`${PATH}/check`, { public_base_url: url }),
  set: (url: string) => api.put<PublicAddressOut>(PATH, { public_base_url: url }),
  clear: () => api.delete<PublicAddressOut>(PATH),
}
