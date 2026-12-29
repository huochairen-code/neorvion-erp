import { ApiError } from '@neorvion/shared';
import { NeorvionThemeRoot } from '@neorvion/theme';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { isCancel } from 'axios';
import { lazy, Suspense, useState } from 'react';
import { BrowserRouter, Navigate, Route, Routes } from 'react-router-dom';
import { WorkbenchLayout } from '@/components/WorkbenchLayout';
import { TenantBridge } from '@/micro/TenantBridge';
import { WujieRouteBridge } from '@/micro/WujieRouteBridge';
import { CopilotPage } from '@/pages/CopilotPage';
import { WorkflowDetailPage } from '@/pages/WorkflowDetailPage';
import { getPopupContainer } from '@/runtime';
import { useCopilotStore } from '@/store';

const InsightCenterPage = lazy(() => import('@/pages/InsightCenterPage'));
const TaskCenterPage = lazy(() => import('@/pages/TaskCenterPage'));
const AIManagementPage = lazy(() => import('@/pages/AIManagementPage'));
const MemorySettingsPage = lazy(() => import('@/pages/MemorySettingsPage'));
const MaterialsPage = lazy(() => import('@/pages/MaterialsPage'));
const ImageGenerationPage = lazy(() => import('@/pages/ImageGenerationPage'));
const ImageEditingPage = lazy(() => import('@/pages/ImageEditingPage'));
const CreativeHistoryPage = lazy(() => import('@/pages/CreativeHistoryPage'));
const AdsPage = lazy(() => import('@/pages/AdsPage'));

function TenantWorkspace() {
  const epoch = useCopilotStore((s) => s.epoch);
  return (
    <Routes>
      <Route element={<WorkbenchLayout key={epoch} />}>
        <Route path="/chat" element={<CopilotPage />} />
        <Route path="/chat/:conversationId" element={<CopilotPage />} />
        <Route
          path="/tasks"
          element={
            <Suspense fallback={<div className="p-6">正在加载任务工作区…</div>}>
              <TaskCenterPage />
            </Suspense>
          }
        />
        <Route path="/drafts" element={<Navigate to="/tasks?tab=drafts" replace />} />
        <Route path="/approvals" element={<Navigate to="/tasks?tab=pending" replace />} />
        <Route path="/workflows" element={<Navigate to="/tasks?tab=workflows" replace />} />
        <Route path="/workflows/:id" element={<WorkflowDetailPage />} />
        <Route path="/tasks/workflows/:id" element={<WorkflowDetailPage />} />
        <Route
          path="/manage"
          element={
            <Suspense fallback={<div className="p-6">正在加载 AI 管理中心…</div>}>
              <AIManagementPage />
            </Suspense>
          }
        />
        <Route path="/evaluations" element={<Navigate to="/manage" replace />} />
        <Route
          path="/insights"
          element={
            <Suspense fallback={<div className="p-6">正在加载主动洞察…</div>}>
              <InsightCenterPage />
            </Suspense>
          }
        />
        <Route
          path="/memories"
          element={
            <Suspense fallback={<div className="p-6">正在加载记忆管理…</div>}>
              <MemorySettingsPage />
            </Suspense>
          }
        />
        <Route
          path="/materials"
          element={
            <Suspense fallback={<div className="p-6">正在加载素材库…</div>}>
              <MaterialsPage />
            </Suspense>
          }
        />
        <Route
          path="/image-generation"
          element={
            <Suspense fallback={<div className="p-6">正在加载图片生成…</div>}>
              <ImageGenerationPage />
            </Suspense>
          }
        />
        <Route
          path="/image-editing"
          element={
            <Suspense fallback={<div className="p-6">正在加载图片编辑…</div>}>
              <ImageEditingPage />
            </Suspense>
          }
        />
        <Route
          path="/ads"
          element={
            <Suspense fallback={<div className="p-6">正在加载广告创作…</div>}>
              <AdsPage />
            </Suspense>
          }
        />
        <Route
          path="/creative-history"
          element={
            <Suspense fallback={<div className="p-6">正在加载创作历史…</div>}>
              <CreativeHistoryPage />
            </Suspense>
          }
        />
        <Route path="/history" element={<Navigate to="/creative-history" replace />} />
        <Route path="/" element={<Navigate to="/chat" replace />} />
        <Route path="*" element={<Navigate to="/chat" replace />} />
      </Route>
    </Routes>
  );
}

export function App() {
  const [client] = useState(
    () =>
      new QueryClient({
        defaultOptions: {
          queries: {
            retry: (n, e) =>
              !(e instanceof ApiError && [401, 403].includes(e.status)) && !isCancel(e) && n < 1,
            refetchOnWindowFocus: false,
          },
        },
      }),
  );
  return (
    <QueryClientProvider client={client}>
      <NeorvionThemeRoot
        appName="copilot"
        getPopupContainer={getPopupContainer}
        className="h-full min-h-0 flex-1"
      >
        <BrowserRouter>
          <WujieRouteBridge />
          <TenantBridge />
          <TenantWorkspace />
        </BrowserRouter>
      </NeorvionThemeRoot>
    </QueryClientProvider>
  );
}
