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

const BASE = '/api/v1';

async function request<T>(path: string, options?: RequestInit): Promise<T> {
  const token = localStorage.getItem('omnipath_token');
  const headers: Record<string, string> = {
    'Content-Type': 'application/json',
    ...(token ? { Authorization: `Bearer ${token}` } : {}),
  };

  const res = await fetch(`${BASE}${path}`, {
    ...options,
    headers: { ...headers, ...(options?.headers as Record<string, string> || {}) },
  });

  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(err.detail || `HTTP ${res.status}`);
  }

  // 204 No Content
  if (res.status === 204) return undefined as unknown as T;
  return res.json();
}

// ---- Auth ----
export const auth = {
  /**
   * Login — API requires email (not username).
   * Accepts email in the `email` field; `username` field also accepts email for OAuth2 compat.
   */
  login: (email: string, password: string) =>
    request<{ access_token: string; refresh_token: string; token_type: string; user_id: string; tenant_id: string }>('/auth/login', {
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
  logout: () => request<void>('/auth/logout', { method: 'POST' }),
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
    created_at:x.created_at, started_at:x.started_at, completed_at:x.completed_at, credits_used:x.cost || 0, paper_cost_cents:x.paper_cost_cents ?? undefined, execution:x.result?.execution,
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
    // Aggregate from multiple endpoints since there is no single /dashboard/stats endpoint
    try {
      const [agentList, missionList] = await Promise.allSettled([
        agents.list({ limit: 100 }),
        missions.list({ limit: 100 }),
      ]);

      const agentData = agentList.status === 'fulfilled' ? agentList.value : [];
      const missionData = missionList.status === 'fulfilled' ? missionList.value : { items: [], total: 0 };

      const activeAgents = Array.isArray(agentData)
        ? agentData.filter((a: Agent) => a.status === 'active' || a.status === 'busy').length
        : 0;

      const missionItems: Mission[] = Array.isArray(missionData)
        ? missionData
        : (missionData as PaginatedResponse<Mission>).items || [];

      const runningMissions = missionItems.filter(
        (m: Mission) => m.status === 'executing' || m.status === 'planning'
      ).length;

      const today = new Date().toDateString();
      const completedToday = missionItems.filter(
        (m: Mission) =>
          m.status === 'completed' &&
          m.completed_at &&
          new Date(m.completed_at).toDateString() === today
      ).length;

      const creditsSpentToday = missionItems
        .filter(
          (m: Mission) =>
            m.completed_at &&
            new Date(m.completed_at).toDateString() === today
        )
        .reduce((sum: number, m: Mission) => sum + (m.credits_used || 0), 0);

      return {
        active_agents: activeAgents,
        running_missions: runningMissions,
        completed_missions_today: completedToday,
        total_credits: null,
        credits_spent_today: creditsSpentToday,
        compliance_score: null,
        system_health: 'unverified',
      };
    } catch {
      return {
        active_agents: 0,
        running_missions: 0,
        completed_missions_today: 0,
        total_credits: null,
        credits_spent_today: 0,
        compliance_score: null,
        system_health: 'degraded',
      };
    }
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
export const health = {
  check: () => fetch('/health').then(r => r.json()),
};
