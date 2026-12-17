import { ApiError } from '@neorvion/shared';
import { NeorvionThemeRoot } from '@neorvion/theme';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { Spin } from 'antd';
import { isCancel } from 'axios';
import { useEffect, useState } from 'react';
import { BrowserRouter, Navigate, Route, Routes } from 'react-router-dom';
import { restoreSession } from '@/api/client';
import { PlatformLayout } from '@/layouts/PlatformLayout';
import { AdminPage } from '@/pages/admin/AdminPage';
import { DataOverviewPage, DataSourcesPage, MetricsPage } from '@/pages/data/DataHubPage';
import { EvalJobDetailPage, EvalOverviewPage, EvalTargetsPage } from '@/pages/eval/EvalHubPage';
import { LoginPage } from '@/pages/LoginPage';
import { OverviewPage } from '@/pages/OverviewPage';
import {
  AuditPage,
  RiskRulesPage,
  SecurityEventDetailPage,
  SecurityEventsPage,
  SecurityOverviewPage,
} from '@/pages/security/SecurityHubPage';
import { useAuthStore } from '@/stores/auth-store';

function Guard({ children }: { children: React.ReactNode }) {
  const status = useAuthStore((s) => s.status);
  if (status === 'initializing') {
    return (
      <div className="flex h-full items-center justify-center">
        <Spin />
      </div>
    );
  }
  if (status !== 'authenticated') return <Navigate to="/login" replace />;
  return children;
}

export function App() {
  const [queryClient] = useState(
    () =>
      new QueryClient({
        defaultOptions: {
          queries: {
            retry: (failureCount, error) =>
              !(error instanceof ApiError && [401, 403].includes(error.status)) &&
              !isCancel(error) &&
              failureCount < 1,
            refetchOnWindowFocus: false,
          },
        },
      }),
  );

  useEffect(() => {
    void restoreSession().catch(() => undefined);
  }, []);

  return (
    <QueryClientProvider client={queryClient}>
      <NeorvionThemeRoot appName="platform" className="h-full min-h-0 flex-1">
        <BrowserRouter>
          <Routes>
            <Route path="/login" element={<LoginPage />} />
            <Route
              element={
                <Guard>
                  <PlatformLayout />
                </Guard>
              }
            >
              <Route path="/" element={<OverviewPage />} />
              <Route path="/data" element={<DataOverviewPage />} />
              <Route path="/data/sources" element={<DataSourcesPage />} />
              <Route path="/data/metrics" element={<MetricsPage />} />
              <Route path="/eval" element={<EvalOverviewPage />} />
              <Route path="/eval/targets" element={<EvalTargetsPage />} />
              <Route path="/eval/jobs/:id" element={<EvalJobDetailPage />} />
              <Route path="/security" element={<SecurityOverviewPage />} />
              <Route path="/security/events" element={<SecurityEventsPage />} />
              <Route path="/security/events/:id" element={<SecurityEventDetailPage />} />
              <Route path="/security/rules" element={<RiskRulesPage />} />
              <Route path="/security/audit" element={<AuditPage />} />
              <Route path="/admin" element={<AdminPage />} />
            </Route>
            <Route path="*" element={<Navigate to="/" replace />} />
          </Routes>
        </BrowserRouter>
      </NeorvionThemeRoot>
    </QueryClientProvider>
  );
}

