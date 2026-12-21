import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import { AuthProvider } from 'react-oidc-context';
import { oidcConfig } from './auth/oidcConfig';
import { ConfirmProvider } from './components/ui/ConfirmDialog';
import { AppShell } from './layouts/AppShell';
import './index.css';

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <AuthProvider {...oidcConfig}>
      <ConfirmProvider>
        <AppShell />
      </ConfirmProvider>
    </AuthProvider>
  </StrictMode>
);
