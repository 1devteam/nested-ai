import React from 'react';
import { useQuery } from '@tanstack/react-query';
import Layout from '../layout/Layout';
import { Card, CardTitle } from '../layout/UI';
import { health } from '../../services/api';

export default function ObservabilityPage() {
  const status = useQuery({queryKey: ['canonical-health'], queryFn: health.check, refetchInterval: 5000});
  const data = status.data;
  return (
    <Layout title="Observability" subtitle="Observed runtime health and source boundary">
      <Card>
        <CardTitle>Backend Health</CardTitle>
        <div style={{ fontFamily: 'JetBrains Mono, monospace', fontSize: 12, lineHeight: 2 }}>
          <div>Endpoint: {window.location.origin}/health</div>
          <div>Readiness: {status.isError ? 'Unavailable' : data?.status ?? 'Unverified'}</div>
          <div>Canonical runtime: {data?.canonical === true ? 'Yes' : data?.canonical === false ? 'No' : 'Unverified'}</div>
          <div>Model mode: {data?.model_mode ?? 'Unverified'}</div>
          <div>Source: {data?.source_data_mode ?? 'Unverified'}</div>
        </div>
        <p>External telemetry dashboards are not qualified through this local health response.</p>
        <pre style={{ whiteSpace: 'pre-wrap', overflowWrap: 'anywhere' }}>
          {data ? JSON.stringify(data, null, 2) : 'No observed response'}
        </pre>
      </Card>
    </Layout>
  );
}
