import React from 'react';
import { useQuery } from '@tanstack/react-query';
import Layout from '../layout/Layout';
import { Card, CardTitle } from '../layout/UI';
import { health } from '../../services/api';

export default function SettingsPage() {
  const status = useQuery({queryKey: ['canonical-health'], queryFn: health.check, refetchInterval: 5000});
  const data = status.data;
  return (
    <Layout title="Settings" subtitle="Active runtime configuration and API access">
      <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 16 }}>
        <Card>
          <CardTitle>API Access</CardTitle>
          <p>Authenticated operations use the selected runtime at this origin.</p>
          <code>{window.location.origin}/api/v1</code>
        </Card>
        <Card>
          <CardTitle>Model dependency</CardTitle>
          <p>Mode: {data?.model_mode ?? 'Unverified'}</p>
          <p>Model available: {data?.model_available === true ? 'Yes' : data?.model_available === false ? 'No' : 'Unverified'}</p>
          <p>No provider configuration is inferred from this view.</p>
        </Card>
        <Card>
          <CardTitle>Runtime and source</CardTitle>
          <p>Readiness: {status.isError ? 'Unavailable' : data?.status ?? 'Unverified'}</p>
          <p>Runtime: {data?.mode ?? 'Unverified'}</p>
          <p>Research source: {data?.research_source ?? 'Unverified'}</p>
          <p>Source data: {data?.source_data_mode ?? 'Unverified'}</p>
        </Card>
        <Card>
          <CardTitle>Authority and accounting</CardTitle>
          <p>Use the governance and enterprise views for current, principal-scoped evidence.</p>
          <p>Actual income: {data?.real_income_verified === true ? 'Verified' : 'Not verified'}</p>
          <p>Paper runtime accounting is not actual cash.</p>
        </Card>
      </div>
    </Layout>
  );
}
