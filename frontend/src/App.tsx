import { createBrowserRouter, RouterProvider, Navigate } from 'react-router-dom'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import './lib/i18n'
import { getToken } from './lib/api'
import { WorkspaceProvider } from './contexts/WorkspaceContext'
import { ToastProvider } from './components/Toast'
import { AppRail } from './components/AppRail'
import { AppHeader } from './components/AppHeader'
import { HeaderSlotProvider } from './components/HeaderSlot'
import { PublicDocumentViewer } from './pages/PublicDocumentViewer'
import { Login } from './pages/Login'
import { OidcCallback } from './pages/OidcCallback'
import TemplateList from './pages/TemplateList'
import WorkspaceList from './pages/WorkspaceList'
import { WorkspaceLayout } from './pages/WorkspaceLayout'
import { TypesAdmin } from './pages/TypesAdmin'
import { BlocsAdmin } from './pages/BlocsAdmin'
import { BlockDocumentList } from './pages/BlockDocumentList'
import { DocumentEditor } from './pages/DocumentEditor'
import { WebhooksAdmin } from './pages/WebhooksAdmin'
import { OidcAdmin } from './pages/OidcAdmin'
import { EventsProducerAdmin } from './pages/EventsProducerAdmin'
import { PublicAddressAdmin } from './pages/PublicAddressAdmin'
import { VaultAdmin } from './pages/VaultAdmin'
import { AutomatesPage } from './pages/AutomatesPage'
import { PrintDocumentPage } from './pages/PrintDocumentPage'
import { UsersAdmin } from './pages/UsersAdmin'
import { ArtifactTypesAdmin } from './pages/ArtifactTypesAdmin'
import { ApiKeysPage } from './pages/ApiKeysPage'
import { RemotePage } from './pages/RemotePage'
import { ContractsAdmin } from './pages/ContractsAdmin'
import { MyProfilePage } from './pages/MyProfilePage'
import { DesignSystemPage } from './pages/DesignSystemPage'
import { InvitePage } from './pages/InvitePage'
import { OnboardingOverlay } from './onboarding/OnboardingOverlay'

const queryClient = new QueryClient({
  defaultOptions: { queries: { retry: false, staleTime: 30_000 } },
})

function ProtectedRoute({ children }: { children: React.ReactNode }) {
  if (!getToken()) return <Navigate to="/login" replace />
  return <>{children}</>
}

/** Layout principal : rail fixe à gauche, en-tête collé, contenu scrollable.
 *  La marge gauche suit `--rail-width` — pas une classe d'espacement, qui
 *  dériverait de la largeur du rail au premier changement de densité. */
function AppLayout({ children }: { children: React.ReactNode }) {
  return (
    <HeaderSlotProvider>
      <div className="flex h-screen bg-paper">
        <AppRail />
        <div
          className="flex flex-1 flex-col overflow-hidden"
          style={{ marginLeft: 'var(--rail-width)' }}
        >
          <AppHeader />
          <main className="flex-1 overflow-y-auto">
            {children}
          </main>
        </div>
        {/* Parcours guidé : monté dans le layout authentifié (a le contexte
            routeur pour useLocation). L'état « fermé pour cette session » vit
            hors composant (variable de module) car AppLayout se remonte à
            chaque navigation. */}
        <OnboardingOverlay />
      </div>
    </HeaderSlotProvider>
  )
}

const router = createBrowserRouter([
  { path: '/login', element: <Login /> },
  { path: '/oidc/callback', element: <OidcCallback /> },

  {
    path: '/templates',
    element: (
      <ProtectedRoute>
        <AppLayout><TemplateList /></AppLayout>
      </ProtectedRoute>
    ),
  },
  {
    path: '/workspaces',
    element: (
      <ProtectedRoute>
        <AppLayout><WorkspaceList /></AppLayout>
      </ProtectedRoute>
    ),
  },
  {
    path: '/ws/:wsSlug',
    element: (
      <ProtectedRoute>
        <AppLayout><WorkspaceLayout /></AppLayout>
      </ProtectedRoute>
    ),
    children: [
      { index: true, element: <Navigate to="blocs" replace /> },
      { path: 'types', element: <TypesAdmin /> },
      { path: 'blocs', element: <BlocsAdmin /> },
      { path: 'blocs/:blocSlug/documents', element: <BlockDocumentList /> },
      { path: 'blocs/:blocSlug/documents/:docId', element: <DocumentEditor /> },
      { path: 'webhooks', element: <WebhooksAdmin /> },
      // Les automates ont quitté le workspace : redirection vers l'écran global.
      { path: 'automations', element: <Navigate to="/automations" replace /> },
    ],
  },
  {
    // Vue d'impression : pas de chrome (rail/en-tête) — un onglet dédié.
    path: '/ws/:wsSlug/blocs/:blocSlug/documents/:docId/print',
    element: (
      <ProtectedRoute>
        <PrintDocumentPage />
      </ProtectedRoute>
    ),
  },
  {
    path: '/automations',
    element: (
      <ProtectedRoute>
        <AppLayout><AutomatesPage /></AppLayout>
      </ProtectedRoute>
    ),
  },
  {
    path: '/admin/vault',
    element: (
      <ProtectedRoute>
        <AppLayout><VaultAdmin /></AppLayout>
      </ProtectedRoute>
    ),
  },
  {
    path: '/admin/oidc',
    element: (
      <ProtectedRoute>
        <AppLayout><OidcAdmin /></AppLayout>
      </ProtectedRoute>
    ),
  },
  {
    path: '/admin/public-address',
    element: (
      <ProtectedRoute>
        <AppLayout><PublicAddressAdmin /></AppLayout>
      </ProtectedRoute>
    ),
  },
  {
    path: '/admin/events-producer',
    element: (
      <ProtectedRoute>
        <AppLayout><EventsProducerAdmin /></AppLayout>
      </ProtectedRoute>
    ),
  },
  {
    path: '/admin/users',
    element: (
      <ProtectedRoute>
        <AppLayout><UsersAdmin /></AppLayout>
      </ProtectedRoute>
    ),
  },
  {
    path: '/admin/artifact-types',
    element: (
      <ProtectedRoute>
        <AppLayout><ArtifactTypesAdmin /></AppLayout>
      </ProtectedRoute>
    ),
  },
  {
    path: '/api-keys',
    element: (
      <ProtectedRoute>
        <AppLayout><ApiKeysPage /></AppLayout>
      </ProtectedRoute>
    ),
  },
  {
    path: '/me',
    element: (
      <ProtectedRoute>
        <AppLayout><MyProfilePage /></AppLayout>
      </ProtectedRoute>
    ),
  },
  {
    path: '/contracts',
    element: (
      <ProtectedRoute>
        <AppLayout><ContractsAdmin /></AppLayout>
      </ProtectedRoute>
    ),
  },
  {
    path: '/admin/remote',
    element: (
      <ProtectedRoute>
        <AppLayout><RemotePage /></AppLayout>
      </ProtectedRoute>
    ),
  },
  // Référence interne du système de design : hors navigation, route directe.
  {
    path: '/design-system',
    element: (
      <ProtectedRoute>
        <DesignSystemPage />
      </ProtectedRoute>
    ),
  },
  { path: '/pub/:docId', element: <PublicDocumentViewer /> },
  // Invitation : page publique (l'invité n'a pas encore de compte utilisable).
  { path: '/invite/:token', element: <InvitePage /> },
  { path: '/', element: <Navigate to="/workspaces" replace /> },
  { path: '*', element: <Navigate to="/workspaces" replace /> },
])

export default function App() {
  return (
    <QueryClientProvider client={queryClient}>
      <ToastProvider>
        <WorkspaceProvider>
          <RouterProvider router={router} />
        </WorkspaceProvider>
      </ToastProvider>
    </QueryClientProvider>
  )
}
