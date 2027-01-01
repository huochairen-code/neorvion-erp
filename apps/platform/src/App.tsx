import { ApiError } from '@neorvion/shared';
import { NeorvionThemeRoot } from '@neorvion/theme';
import { QueryClient, QueryClientProvider, useQuery, useQueryClient } from '@tanstack/react-query';
import { Spin } from 'antd';
import { isCancel } from 'axios';
import { useEffect, useState } from 'react';
import { BrowserRouter, Navigate, Route, Routes } from 'react-router-dom';
import { expireSession, restoreSession } from '@/api/client';
import { getMe } from '@/api/platform';
import { PlatformLayout } from '@/layouts/PlatformLayout';
import { AdminPage } from '@/pages/admin/AdminPage';
import { DataOverviewPage, DataSourcesPage, MetricsPage } from '@/pages/data/DataHubPage';
import { PerformancePage } from '@/pages/data/PerformancePage';
import {
  GovernanceDashboardPage,
  GovernanceFeedbackPage,
  GovernanceSampleDetailPage,
  GovernanceSamplesPage,
} from '@/pages/data/GovernancePage';
import { RuntimePage, TraceDetailPage } from '@/pages/data/RuntimePage';
import { ExperimentCreatePage } from '@/pages/eval/ExperimentCreatePage';
import { ExperimentDetailPage } from '@/pages/eval/ExperimentDetailPage';
import { ExperimentsPage } from '@/pages/eval/ExperimentsPage';
import { EvalJobDetailPage, EvalOverviewPage, EvalTargetsPage } from '@/pages/eval/EvalHubPage';
import { EvalComparePage } from '@/pages/eval/EvalComparePage';
import { EvalGatesPage } from '@/pages/eval/EvalGatesPage';
import { EvalPlansPage } from '@/pages/eval/EvalPlansPage';
import { EvalRegressionPage } from '@/pages/eval/EvalRegressionPage';
import { EvalReleasePage } from '@/pages/eval/EvalReleasePage';
import { OptimizationPage } from '@/pages/eval/OptimizationPage';
import {
  ModelBudgetsPage,
  ModelCallsPage,
  ModelCostPage,
  ModelRoutingPage,
  ModelsPage,
} from '@/pages/models/ModelsHubPage';
import { ReportsPage } from '@/pages/reports/ReportsPage';
import { LoginPage } from '@/pages/LoginPage';
import { OverviewPage } from '@/pages/OverviewPage';
import {
  AlertsPage,
  AuditPage,
  RiskRulesPage,
  SecurityEventDetailPage,
  SecurityEventsPage,
  SecurityOverviewPage,
} from '@/pages/security/SecurityHubPage';
import {
  SecurityEvalJobsPage,
  SecurityEvalReportPage,
  SecurityFindingDetailPage,
  SecurityFindingsPage,
  SecurityRegressionTrackPage,
  SecurityScenariosPage,
} from '@/pages/security/SecurityEvalPage';
import { useAuthStore } from '@/stores/auth-store';

function Guard({ children }: { children: React.ReactNode }) {
  const status = useAuthStore((s) => s.status);
  const me = useQuery({
    queryKey: ['platform-me'],
    queryFn: getMe,
    enabled: status === 'authenticated',
    retry: false,
  });
  const client = useQueryClient();
  useEffect(() => {
    if (status === 'authenticated' && me.error) {
      expireSession();
      client.clear();
    }
  }, [status, me.error, client]);
  if (status === 'initializing' || (status === 'authenticated' && me.isLoading)) {
    return (
      <div className="flex h-full items-center justify-center">
        <Spin />
      </div>
    );
  }
  if (status !== 'authenticated') return <Navigate to="/login" replace />;
  if (me.error) return <Navigate to="/login" replace />;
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
              <Route path="/data/sync" element={<DataSourcesPage />} />
              <Route path="/data/metrics" element={<MetricsPage />} />
              <Route path="/data/runtime" element={<RuntimePage />} />
              <Route path="/data/performance" element={<PerformancePage />} />
              <Route path="/data/governance" element={<GovernanceDashboardPage />} />
              <Route path="/data/governance/feedbacks" element={<GovernanceFeedbackPage />} />
              <Route path="/data/governance/samples" element={<GovernanceSamplesPage />} />
              <Route path="/data/governance/samples/:id" element={<GovernanceSampleDetailPage />} />
              <Route path="/data/traces/:source/:tenantId/:traceId" element={<TraceDetailPage />} />
              <Route path="/eval" element={<EvalOverviewPage />} />
              <Route path="/eval/optimization" element={<OptimizationPage />} />
              <Route path="/eval/targets" element={<EvalTargetsPage />} />
              <Route path="/eval/experiments" element={<ExperimentsPage />} />
              <Route path="/eval/experiments/new" element={<ExperimentCreatePage />} />
              <Route path="/eval/experiments/:id" element={<ExperimentDetailPage />} />
              <Route path="/eval/plans" element={<EvalPlansPage />} />
              <Route path="/eval/jobs/:id" element={<EvalJobDetailPage />} />
              <Route path="/eval/compare" element={<EvalComparePage />} />
              <Route path="/eval/regression" element={<EvalRegressionPage />} />
              <Route path="/eval/gates" element={<EvalGatesPage />} />
              <Route path="/eval/releases" element={<EvalReleasePage />} />
              <Route path="/models" element={<ModelsPage />} />
              <Route path="/models/routing" element={<ModelRoutingPage />} />
              <Route path="/models/cost" element={<ModelCostPage />} />
              <Route path="/models/budgets" element={<ModelBudgetsPage />} />
              <Route path="/models/calls" element={<ModelCallsPage />} />
              <Route path="/reports" element={<ReportsPage />} />
              <Route path="/security" element={<SecurityOverviewPage />} />
              <Route path="/security/eval" element={<SecurityEvalJobsPage />} />
              <Route path="/security/eval/scenarios" element={<SecurityScenariosPage />} />
              <Route path="/security/eval/findings" element={<SecurityFindingsPage />} />
              <Route path="/security/eval/findings/:id" element={<SecurityFindingDetailPage />} />
              <Route path="/security/eval/regression" element={<SecurityRegressionTrackPage />} />
              <Route path="/security/eval/:id" element={<SecurityEvalReportPage />} />
              <Route path="/security/events" element={<SecurityEventsPage />} />
              <Route path="/security/events/:id" element={<SecurityEventDetailPage />} />
              <Route path="/security/rules" element={<RiskRulesPage />} />
              <Route path="/security/alerts" element={<AlertsPage />} />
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

