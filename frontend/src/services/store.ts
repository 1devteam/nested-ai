import { create } from 'zustand';
import { persist, createJSONStorage } from 'zustand/middleware';

export interface AuthTokens {
  access_token: string;
  refresh_token: string;
  token_type: string;
  user_id: string;
  tenant_id: string;
}

interface AuthState {
  token: string | null;
  refreshToken: string | null;
  userId: string | null;
  tenantId: string | null;
  sessionKey: string | null;
  username: string | null;
  isAuthenticated: boolean;
  setAuth: (tokens: AuthTokens, username: string) => void;
  renewAuth: (sessionKey: string, tokens: AuthTokens) => boolean;
  logout: () => void;
}

const emptySession = {
  token: null, refreshToken: null, userId: null, tenantId: null,
  sessionKey: null, username: null, isAuthenticated: false,
};

// Retire the old duplicated persistent access-token store. A fresh login is
// required on upgrade; new refresh credentials are retained only per tab.
try {
  localStorage.removeItem('omnipath_token');
  localStorage.removeItem('omnipath-auth');
} catch { /* Storage may be blocked in a restricted browser. */ }

export const useAuthStore = create<AuthState>()(
  persist(
    (set, get) => ({
      ...emptySession,
      setAuth: (tokens, username) => set({
        token: tokens.access_token, refreshToken: tokens.refresh_token,
        userId: tokens.user_id, tenantId: tokens.tenant_id,
        sessionKey: crypto.randomUUID(), username, isAuthenticated: true,
      }),
      renewAuth: (sessionKey, tokens) => {
        const current = get();
        if (!current.isAuthenticated || current.sessionKey !== sessionKey ||
            current.userId !== tokens.user_id || current.tenantId !== tokens.tenant_id ||
            !tokens.access_token || !tokens.refresh_token) return false;
        set({ token: tokens.access_token, refreshToken: tokens.refresh_token });
        return true;
      },
      logout: () => set(emptySession),
    }),
    { name: 'nested-auth-session', storage: createJSONStorage(() => sessionStorage) }
  )
);

interface UIState {
  sidebarCollapsed: boolean;
  activePage: string;
  toggleSidebar: () => void;
  setActivePage: (page: string) => void;
}

export const useUIStore = create<UIState>((set) => ({
  sidebarCollapsed: false,
  activePage: 'overview',
  toggleSidebar: () => set((s) => ({ sidebarCollapsed: !s.sidebarCollapsed })),
  setActivePage: (page) => set({ activePage: page }),
}));
