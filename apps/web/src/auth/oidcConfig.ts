import type { AuthProviderProps } from 'react-oidc-context';
import { workspaceSigninTarget } from '../layouts/workspaceLocation';

const origin = typeof window !== 'undefined' ? window.location.origin : 'http://localhost';

/** Keycloak 26 Public SPA Client (Standard Flow + PKCE，同源 /auth 代理路径) */
export const oidcConfig: AuthProviderProps = {
  authority: import.meta.env.VITE_OIDC_AUTHORITY || `${origin}/auth/realms/ai-kb`,
  client_id: import.meta.env.VITE_OIDC_CLIENT_ID || 'ai-kb-web',
  redirect_uri: `${origin}/`,
  post_logout_redirect_uri: `${origin}/`,
  response_type: 'code',
  scope: 'openid profile email',
  automaticSilentRenew: true,
  onSigninCallback: (user) => {
    window.history.replaceState({}, document.title, workspaceSigninTarget(user?.state));
    window.dispatchEvent(new PopStateEvent('popstate'));
  },
};
