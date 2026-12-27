import React from 'react';
import { useQuery } from '@tanstack/react-query';
import { useNavigate } from 'react-router-dom';
import Layout from '../layout/Layout';
import { StatCard, Card, CardTitle, Badge, Btn, Spinner } from '../layout/UI';
import { dashboard, missions, health } from '../../services/api';
import type { Mission } from '../../types';

function statusBadgeVariant(status: string) {
  if (status === 'completed') return 'active';
  if (status === 'executing' || status === 'planning') return 'info';
  if (status === 'failed') return 'error';
  if (status === 'cancelled') return 'inactive';
  return 'pending';
}

function timeAgo(iso: string) {
  const diff = Date.now() - new Date(iso).getTime();
  const m = Math.floor(diff / 60000);
  if (m < 1) return 'just now';
  if (m < 60) return `${m}m ago`;
  const h = Math.floor(m / 60);
  if (h < 24) return `${h}h ago`;
  return `${Math.floor(h / 24)}d ago`;
}

export default function OverviewPage() {
  const navigate = useNavigate();

  const { data: stats, isLoading: statsLoading } = useQuery({
    queryKey: ['dashboard-stats'],
    queryFn: dashboard.stats,
    refetchInterval: 30000,
  });

  const { data: recentMissions, isLoading: missionsLoading, isError: missionsError } = useQuery({
    queryKey: ['missions-recent'],
    queryFn: () => missions.list({ limit: 6 }),
    refetchInterval: 15000,
  });

  const runtime = useQuery({ queryKey: ['canonical-health'], queryFn: health.check, refetchInterval: 5000 });
  const observed = runtime.isError ? undefined : runtime.data;
  const source = observed?.public_source_last_read;
  const website = observed?.public_website_last_read;
  type Status = { label: string; detail: string; status: string; variant: 'active'|'pending'|'error'|'inactive'|'info' };
  const systemStatus: Status[] = [
    { label: 'Canonical runtime', detail: observed?.mode ?? 'No observed response',
      status: observed?.status === 'ok' && observed.canonical ? 'Ready' : 'Not verified',
      variant: observed?.status === 'ok' && observed.canonical ? 'active' : 'pending' },
    { label: 'LLM model', detail: observed?.model_mode === 'disabled' ? 'No model client required' : observed?.model_mode ?? 'No observed response',
      status: observed?.model_mode === 'disabled' ? 'Disabled' : observed?.model_available === true ? 'Available' : observed?.model_available === false ? 'Unavailable' : 'Not verified',
      variant: observed?.model_mode === 'disabled' ? 'inactive' : observed?.model_available === true ? 'active' : 'pending' },
    { label: 'Research source', detail: observed?.research_source === 'austin_issued_permits' ? 'City of Austin · public permit records' : observed?.research_source ?? 'No observed response',
      status: observed?.source_data_mode === 'actual_public_read_only' ? 'Read-only' : observed?.source_data_mode === 'fixture' ? 'Fixture' : 'Not verified',
      variant: observed?.source_data_mode ? 'info' : 'pending' },
    { label: 'Last public-source read', detail: source?.at ?? 'No source observation recorded',
      status: source?.status ?? 'Not checked', variant: source?.status === 'observed' ? 'active' : source?.status === 'unavailable' ? 'error' : 'pending' },
    ...(website ? [{label:website.documents_enabled ? 'Public document research' : 'Public homepage research',detail:website.url ?? 'Delegated; no website read yet',status:website.status ?? 'Not checked',variant: (website.status === 'observed' ? 'active' : website.status === 'unavailable' ? 'error' : 'info') as Status['variant']}] : []),
    { label: 'Actual income', detail: observed?.mode === 'paper' ? 'Paper book only; no real money' : 'Requires separate evidence',
      status: observed?.real_income_verified === true ? 'Verified' : 'Not verified',
      variant: observed?.real_income_verified === true ? 'active' : 'inactive' },
    { label: 'Independent component checks', detail: 'No separate database, broker, MCP or telemetry status asserted here',
      status: 'Not verified', variant: 'inactive' },
  ];

  const missionList: Mission[] = Array.isArray(recentMissions)
    ? recentMissions
    : (recentMissions as { items?: Mission[] })?.items || [];

  return (
    <Layout
      title="Command Overview"
      subtitle="Observed runtime status and recent work · bounded to 100 records"
      actions={
        <Btn variant="primary" onClick={() => navigate('/missions/new')}>
          <svg width="14" height="14" fill="none" stroke="currentColor" strokeWidth="2.5" viewBox="0 0 24 24">
            <line x1="12" y1="5" x2="12" y2="19" /><line x1="5" y1="12" x2="19" y2="12" />
          </svg>
          Launch Mission
        </Btn>
      }
    >
      {/* Stats Grid */}
      {statsLoading ? (
        <div style={{ display: 'flex', justifyContent: 'center', padding: 40 }}><Spinner size={32} /></div>
      ) : (
        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(4, 1fr)', gap: 16, marginBottom: 24 }}>
          <StatCard
            label="Registered Agents"
            value={stats?.registered_agents ?? 'Not verified'}
            delta={stats?.active_agents == null ? 'Active count unavailable' : `${stats.active_agents} active · latest 100`}
            deltaDir="neutral"
          />
          <StatCard
            label="Missions Running"
            value={stats?.running_missions ?? 'Not verified'}
            delta={stats?.completed_missions_today == null ? 'Completion count unavailable' : `${stats.completed_missions_today} completed today · latest 100`}
            deltaDir="neutral"
          />
          <StatCard
            label={observed?.mode === 'paper' ? 'Paper Mission Cost Today' : 'Mission Cost Today'}
            value={observed?.mode === 'paper'
              ? stats?.paper_cost_cents_today == null ? 'Not verified' : '$'+(stats.paper_cost_cents_today/100).toFixed(2)
              : stats?.credits_spent_today == null ? 'Not verified' : stats.credits_spent_today.toLocaleString()+' credits'}
            delta={observed?.mode === 'paper' ? 'Paper only · latest 100 missions' : 'Latest 100 missions'}
            deltaDir="neutral"
          />
          <StatCard
            label="Compliance Score"
            value={stats?.compliance_score == null ? "Not verified" : stats.compliance_score+"%"}
            delta="Independent evidence required"
            deltaDir="neutral"
            progress={stats?.compliance_score ?? undefined}
            progressVariant="success"
          />
        </div>
      )}

      {/* Two-column grid */}
      <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 16 }}>
        {/* Recent Missions */}
        <Card>
          <CardTitle>Recent Missions</CardTitle>
          {missionsLoading ? (
            <div style={{ display: 'flex', justifyContent: 'center', padding: 24 }}><Spinner /></div>
          ) : missionsError ? (
            <div style={{ color: "var(--warning)", padding: 12 }}>Recent missions unavailable.</div>
          ) : missionList.length === 0 ? (
            <div style={{ color: 'var(--text-3)', fontSize: 13, padding: '12px 0' }}>
              No missions yet. <span
                style={{ color: 'var(--accent)', cursor: 'pointer' }}
                onClick={() => navigate('/missions/new')}
              >Launch your first mission →</span>
            </div>
          ) : (
            <div style={{ display: 'flex', flexDirection: 'column', gap: 0 }}>
              {missionList.slice(0, 6).map((m) => (
                <div
                  key={m.mission_id}
                  onClick={() => navigate(`/missions/${m.mission_id}`)}
                  style={{
                    display: 'flex', alignItems: 'flex-start', gap: 12,
                    padding: '10px 0', borderBottom: '1px solid var(--border)',
                    cursor: 'pointer',
                  }}
                >
                  <div style={{
                    width: 28, height: 28, borderRadius: '50%', flexShrink: 0,
                    display: 'flex', alignItems: 'center', justifyContent: 'center',
                    fontSize: 11, fontWeight: 700,
                    background: m.status === 'completed' ? 'rgba(34,211,160,0.15)' :
                      m.status === 'executing' || m.status === 'planning' ? 'rgba(108,99,255,0.15)' :
                      m.status === 'failed' ? 'rgba(239,68,68,0.15)' : 'rgba(245,158,11,0.15)',
                    color: m.status === 'completed' ? 'var(--success)' :
                      m.status === 'executing' || m.status === 'planning' ? 'var(--accent)' :
                      m.status === 'failed' ? 'var(--danger)' : 'var(--warning)',
                  }}>
                    {m.status === 'completed' ? '✓' : m.status === 'executing' ? '⚡' : m.status === 'failed' ? '✗' : '⏳'}
                  </div>
                  <div style={{ flex: 1, minWidth: 0 }}>
                    <div style={{ fontSize: 13, fontWeight: 500, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                      {m.goal.slice(0, 60)}{m.goal.length > 60 ? '…' : ''}
                    </div>
                    <div style={{ fontSize: 11, color: 'var(--text-2)', marginTop: 2 }}>
                      <Badge variant={statusBadgeVariant(m.status)}>{m.status}</Badge>
                      {' · '}
                      {m.created_at ? timeAgo(m.created_at) : ''}
                      {m.credits_used ? ` · ${m.credits_used} credits` : ''}
                    </div>
                  </div>
                </div>
              ))}
            </div>
          )}
          <div style={{ marginTop: 12 }}>
            <Btn variant="ghost" size="sm" onClick={() => navigate('/missions')}>
              View all missions →
            </Btn>
          </div>
        </Card>

        {/* System Status */}
        <Card>
          <CardTitle>System Status</CardTitle>
          <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
            {systemStatus.map((item) => (
              <div key={item.label} style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', padding: '8px 0', borderBottom: '1px solid var(--border)' }}>
                <div>
                  <div style={{ fontSize: 13, fontWeight: 500 }}>{item.label}</div>
                  <div style={{ fontSize: 11, color: 'var(--text-2)', marginTop: 2 }}>{item.detail}</div>
                </div>
                <Badge variant={item.variant}>{item.status}</Badge>
              </div>
            ))}
          </div>
        </Card>
      </div>
    </Layout>
  );
}
