/**
 * OmniPath v2 — API Service Layer
 * All calls route to the backend at /api/v1/*
 * In production the frontend is served from the same origin as the API.
 */

import type {
  Agent,
  Mission,
  Policy,
  AuditEvent,
  EconomyStats,
  Transaction,
  DashboardStats,
  PaginatedResponse,
  Lead,
  Opportunity,
  Proposal,
  Deal,
  RevenueDashboard,
} from '../types';

import { useAuthStore, type AuthTokens } from './store';

const BASE = '/api/v1';

type AuthSnapshot = ReturnType<typeof useAuthStore.getState>;
let refreshInFlight: { sessionKey: string; promise: Promise<string | null> } | undefined;

function clearIfCurrent(sessionKey: string | null) {
  const current = useAuthStore.getState();
  if (current.sessionKey === sessionKey) current.logout();
}

async function renewSession(original: AuthSnapshot): Promise<string | null> {
  const current = useAuthStore.getState();
  if (!original.sessionKey || current.sessionKey !== original.sessionKey || !current.isAuthenticated) return null;
  if (current.token !== original.token && current.token) return current.token;
  if (!current.refreshToken) {
    clearIfCurrent(original.sessionKey);
    return null;
  }
  const key = original.sessionKey;
  if (refreshInFlight?.sessionKey === key) return refreshInFlight.promise;
  const promise = (async () => {
    const response = await fetch(BASE + '/auth/refresh', {
      method: 'POST', headers: {'Content-Type':'application/json'},
      body: JSON.stringify({refresh_token:current.refreshToken}), cache: 'no-store',
    });
    if (response.status === 401 || response.status === 403) {
      clearIfCurrent(key);
      return null;
    }
    if (!response.ok) throw new Error('Session renewal temporarily unavailable; retry when the runtime is ready.');
    const tokens: AuthTokens = await response.json();
    if (!useAuthStore.getState().renewAuth(key, tokens)) {
      clearIfCurrent(key);
      return null;
    }
    return tokens.access_token;
  })();
  refreshInFlight = {sessionKey:key, promise};
  try { return await promise; }
  finally { if (refreshInFlight?.promise === promise) refreshInFlight = undefined; }
}

async function request<T>(path: string, options?: RequestInit): Promise<T> {
  const initial = useAuthStore.getState();
  const publicAuth = path === '/auth/login' || path === '/auth/register';
  const method = (options?.method ?? 'GET').toUpperCase();
  const headers = new Headers(options?.headers);
  headers.set('Content-Type', 'application/json');
  const perform = (token: string | null) => {
    const attempt = new Headers(headers);
    if (token) attempt.set('Authorization', 'Bearer ' + token);
    else attempt.delete('Authorization');
    return fetch(BASE + path, {...options, headers:attempt});
  };
  let res = await perform(publicAuth ? null : initial.token);
  if (!publicAuth && res.status === 401) {
    // A stable idempotency key survives the single retry. Never silently
    // repeat an unkeyed mutation whose execution outcome is uncertain.
    const renewed = await renewSession(initial);
    if (renewed && useAuthStore.getState().sessionKey === initial.sessionKey) {
      if (method === 'GET' || method === 'HEAD' || headers.has('Idempotency-Key') || path === '/auth/logout') {
        res = await perform(renewed);
        if (res.status === 401) clearIfCurrent(initial.sessionKey);
      } else {
        throw new Error('Session renewed. Please review and retry the operation.');
      }
    } else {
      clearIfCurrent(initial.sessionKey);
      throw new Error('Your session ended. Please sign in again.');
    }
  }

  // Never return an outstanding request from another local sign-in session.
  if (!publicAuth && initial.sessionKey !== useAuthStore.getState().sessionKey) {
    throw new Error('Session changed; previous response discarded.');
  }
  if (!res.ok) {
    const err = await res.json().catch(() => ({detail:res.statusText}));
    const detail = typeof err.detail === 'string' ? err.detail : err.detail?.reason;
    throw new Error(detail || `HTTP ${res.status}`);
  }
  if (res.status === 204) return undefined as unknown as T;
  const data = await res.json();
  if (!publicAuth && initial.sessionKey !== useAuthStore.getState().sessionKey) {
    throw new Error('Session changed; previous response discarded.');
  }
  return data;
}

// ---- Auth ----
export const auth = {
  /**
   * Login — API requires email (not username).
   * Accepts email in the `email` field; `username` field also accepts email for OAuth2 compat.
   */
  login: (email: string, password: string) =>
    request<AuthTokens>('/auth/login', {
      method: 'POST',
      body: JSON.stringify({ email, password }),
    }),
  /**
   * Register — email + password required, name optional.
   */
  register: (email: string, password: string, name?: string) =>
    request<{ user_id: string; email: string }>('/auth/register', {
      method: 'POST',
      body: JSON.stringify({ email, password, ...(name ? { name } : {}) }),
    }),
  me: () => request<{ id: string; email: string; name: string; tenant_id: string }>('/auth/me'),
  logout: () => {
    const refresh_token = useAuthStore.getState().refreshToken;
    return request<void>('/auth/logout', {method:'POST', ...(refresh_token ? {body:JSON.stringify({refresh_token})} : {})});
  },
};

// ---- Agents ----
export const agents = {
  list: (params?: { tenant_id?: string; status?: string; limit?: number }) => {
    const qs = new URLSearchParams(params as Record<string, string>).toString();
    return request<Array<Agent & {id: string; type: Agent["agent_type"]}>>(`/agents${qs ? '?' + qs : ''}`).then(rows => rows.map(a => ({...a, agent_id: a.id, agent_type: a.type})));
  },
  get: (id: string) => request<Agent>(`/agents/${id}`),
  create: (data: Partial<Agent>) =>
    request<Agent>('/agents', { method: 'POST', body: JSON.stringify(data) }),
  update: (id: string, data: Partial<Agent>) =>
    request<Agent>(`/agents/${id}`, { method: 'PUT', body: JSON.stringify(data) }),
  delete: (id: string) => request<void>(`/agents/${id}`, { method: 'DELETE' }),
  getCapabilities: (id: string) =>
    request<{ capabilities: string[]; tools: string[] }>(`/agents/${id}/capabilities`),
};

// ---- Missions ----
type NativeMission = {id: string; objective: string; status: string; agent_id: string; tenant_id: string; created_at: string; started_at?: string; completed_at?: string; result?: {artifacts?: unknown[]; terminal_receipt?: string; execution?: string; model_used?: boolean}; steps?: Mission["steps"]; cost?: number; paper_cost_cents?: number|null; error?: string};
function missionView(x: NativeMission): Mission {
  const status = (x.status === 'running' ? 'executing' : x.status) as Mission["status"];
  return {mission_id:x.id, goal:x.objective, status, agent_id:x.agent_id, tenant_id:x.tenant_id,
    created_at:x.created_at, started_at:x.started_at, completed_at:x.completed_at, credits_used:x.cost || 0, paper_cost_cents:x.paper_cost_cents ?? undefined, execution:x.result?.execution, model_used:x.result?.model_used,
    steps:x.steps, result:x.result ? {summary:x.result.terminal_receipt ? 'Verified receipt: '+x.result.terminal_receipt : 'Result received', output:JSON.stringify(x.result.artifacts ?? [],null,2), success:status==='completed'} : undefined};
}
export const missions = {
  list: async (params?: { tenant_id?: string; status?: string; limit?: number; offset?: number }) => {
    const qs = new URLSearchParams({...params, ...(params?.status==='executing' ? {status:'running'} : {})} as Record<string,string>).toString();
    const rows = await request<NativeMission[]>(`/missions${qs ? '?' + qs : ''}`);
    return {items:rows.map(missionView),total:rows.length};
  },
  get: (id: string) => request<NativeMission>(`/missions/${id}`).then(missionView),
  create: (data: { goal: string; agent_id: string }) =>
    request<NativeMission>('/missions', {method:'POST',body:JSON.stringify({objective:data.goal,agent_id:data.agent_id}),headers:{'Idempotency-Key':crypto.randomUUID()}}).then(missionView),
  cancel: (id: string) => request<NativeMission>(`/missions/${id}/cancel`,{method:'POST',headers:{'Idempotency-Key':crypto.randomUUID()}}).then(missionView),
  getResult: (id: string) => request<NativeMission>(`/missions/${id}`).then(missionView),
};

// ---- Economy ----
export const economy = {
  stats: (tenant_id?: string) => {
    const qs = tenant_id ? `?tenant_id=${tenant_id}` : '';
    return request<EconomyStats>(`/economy/stats${qs}`);
  },
  transactions: (params?: { agent_id?: string; limit?: number }) => {
    const qs = new URLSearchParams(params as Record<string, string>).toString();
    return request<Transaction[]>(`/economy/transactions${qs ? '?' + qs : ''}`);
  },
  allocate: (agent_id: string, amount: number, reason: string) =>
    request<Transaction>('/economy/allocate', {
      method: 'POST',
      body: JSON.stringify({ agent_id, amount, reason }),
    }),
};

// ---- Governance / Policies ----
export const governance = {
  listPolicies: () => request<Policy[]>('/policies'),
  getPolicy: (id: string) => request<Policy>(`/policies/${id}`),
  createPolicy: (data: Partial<Policy>) =>
    request<Policy>('/policies', { method: 'POST', body: JSON.stringify(data) }),
  updatePolicy: (id: string, data: Partial<Policy>) =>
    request<Policy>(`/policies/${id}`, { method: 'PUT', body: JSON.stringify(data) }),
  deletePolicy: (id: string) =>
    request<void>(`/policies/${id}`, { method: 'DELETE' }),
};

// ---- Audit ----
export const audit = {
  events: (params?: { limit?: number; offset?: number; event_type?: string }) => {
    const qs = new URLSearchParams(params as Record<string, string>).toString();
    return request<AuditEvent[]>(`/audit/events${qs ? '?' + qs : ''}`);
  },
  complianceScore: () => request<{ score: number; status: string; last_checked: string }>('/audit/compliance-score'),
};

// ---- Dashboard ----
export const dashboard = {
  stats: async (): Promise<DashboardStats> => {
    // These are bounded reads, not an authoritative total across the enterprise.
    const [agentList, missionList] = await Promise.allSettled([
      agents.list({ limit: 100 }),
      missions.list({ limit: 100 }),
    ]);
    const agentData = agentList.status === 'fulfilled' ? agentList.value : null;
    const missionData = missionList.status === 'fulfilled' ? missionList.value.items : null;
    const today = new Date().toDateString();
    const terminalToday = missionData?.filter(m => m.completed_at &&
      new Date(m.completed_at).toDateString() === today);
    return {
      registered_agents: agentData?.length ?? null,
      active_agents: agentData?.filter(a => a.status === 'active' || a.status === 'busy').length ?? null,
      running_missions: missionData?.filter(m => m.status === 'executing' || m.status === 'planning').length ?? null,
      completed_missions_today: terminalToday?.filter(m => m.status === 'completed').length ?? null,
      total_credits: null,
      credits_spent_today: terminalToday?.reduce((sum, m) => sum + m.credits_used, 0) ?? null,
      paper_cost_cents_today: terminalToday && terminalToday.every(m => m.paper_cost_cents !== undefined)
        ? terminalToday.reduce((sum, m) => sum + (m.paper_cost_cents ?? 0), 0) : null,
      compliance_score: null,
      system_health: agentData && missionData ? 'unverified' : 'degraded',
    };
  },
};

// ---- Revenue Pipeline ----
export const revenue = {
  // Dashboard
  dashboard: () => request<RevenueDashboard>('/revenue/dashboard'),

  // Leads
  listLeads: (params?: { status?: string; industry?: string; limit?: number; offset?: number }) => {
    const qs = new URLSearchParams(params as Record<string, string>).toString();
    return request<PaginatedResponse<Lead>>(`/revenue/leads${qs ? '?' + qs : ''}`);
  },
  getLead: (id: string) => request<Lead>(`/revenue/leads/${id}`),
  createLead: (data: Partial<Lead>) =>
    request<Lead>('/revenue/leads', { method: 'POST', body: JSON.stringify(data) }),
  updateLead: (id: string, data: Partial<Lead>) =>
    request<Lead>(`/revenue/leads/${id}`, { method: 'PATCH', body: JSON.stringify(data) }),
  deleteLead: (id: string) =>
    request<void>(`/revenue/leads/${id}`, { method: 'DELETE' }),
  qualifyLead: (id: string, params: { value_proposition: string; ideal_customer_profile: string }) =>
    request<{ lead: Lead; opportunity?: Opportunity; qualification_score: number }>(
      `/revenue/leads/${id}/qualify`,
      { method: 'POST', body: JSON.stringify(params) }
    ),

  // Pipeline (Opportunities)
  pipeline: (params?: { status?: string; limit?: number }) => {
    const qs = new URLSearchParams(params as Record<string, string>).toString();
    return request<PaginatedResponse<Opportunity>>(`/revenue/pipeline${qs ? '?' + qs : ''}`);
  },
  getOpportunity: (id: string) => request<Opportunity>(`/revenue/opportunities/${id}`),

  // Proposals
  listProposals: (params?: { opportunity_id?: string; status?: string; limit?: number }) => {
    const qs = new URLSearchParams(params as Record<string, string>).toString();
    return request<PaginatedResponse<Proposal>>(`/revenue/proposals${qs ? '?' + qs : ''}`);
  },
  generateProposal: (opportunity_id: string, params: { value_proposition: string }) =>
    request<Proposal>(`/revenue/opportunities/${opportunity_id}/generate-proposal`, {
      method: 'POST',
      body: JSON.stringify(params),
    }),

  // Deals
  listDeals: (params?: { status?: string; limit?: number }) => {
    const qs = new URLSearchParams(params as Record<string, string>).toString();
    return request<PaginatedResponse<Deal>>(`/revenue/deals${qs ? '?' + qs : ''}`);
  },

  // Full pipeline saga
  runSaga: (lead_id: string, params: {
    value_proposition: string;
    ideal_customer_profile: string;
    send_outreach?: boolean;
  }) =>
    request<{ opportunity_id?: string; proposal_id?: string; deal_id?: string; deal_value?: number }>(
      '/revenue/run-deal-saga',
      { method: 'POST', body: JSON.stringify({ lead_id, ...params }) }
    ),
};

// ---- Workforces ----
export const workforces = {
  list: () => request<{ items: unknown[]; total: number }>('/workforces'),
  get: (id: string) => request<unknown>(`/workforces/${id}`),
  create: (data: { name: string; description?: string; agent_ids?: string[] }) =>
    request<unknown>('/workforces', { method: 'POST', body: JSON.stringify(data) }),
  runMission: (id: string, goal: string) =>
    request<unknown>(`/workforces/${id}/run`, {
      method: 'POST',
      body: JSON.stringify({ goal }),
    }),
};

// ---- Health ----
export interface RuntimeHealth {
  status?: string;
  mode?: string;
  canonical?: boolean;
  model_mode?: string;
  model_available?: boolean;
  research_source?: string;
  source_data_mode?: string;
  real_income_verified?: boolean;
  public_source_last_read?: { status?: string; at?: string; discovery_requests?: number; readback_requests?: number };
  public_website_last_read?: { documents_enabled?: boolean; status?: string; at?: string; url?: string; discovery_requests?: number; readback_requests?: number };
}
export const health = {
  check: async (): Promise<RuntimeHealth> => {
    const response = await fetch('/health', { cache: 'no-store' });
    const data = await response.json();
    if (!data || typeof data.status !== 'string') throw new Error('Runtime status unavailable');
    return data;
  },
};
