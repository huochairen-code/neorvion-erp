import { jsx as _jsx, jsxs as _jsxs } from "react/jsx-runtime";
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
    return (_jsx(Routes, { children: _jsxs(Route, { element: _jsx(WorkbenchLayout, {}, epoch), children: [_jsx(Route, { path: "/chat", element: _jsx(CopilotPage, {}) }), _jsx(Route, { path: "/chat/:conversationId", element: _jsx(CopilotPage, {}) }), _jsx(Route, { path: "/tasks", element: _jsx(Suspense, { fallback: _jsx("div", { className: "p-6", children: "\u6B63\u5728\u52A0\u8F7D\u4EFB\u52A1\u5DE5\u4F5C\u533A\u2026" }), children: _jsx(TaskCenterPage, {}) }) }), _jsx(Route, { path: "/drafts", element: _jsx(Navigate, { to: "/tasks?tab=drafts", replace: true }) }), _jsx(Route, { path: "/approvals", element: _jsx(Navigate, { to: "/tasks?tab=pending", replace: true }) }), _jsx(Route, { path: "/workflows", element: _jsx(Navigate, { to: "/tasks?tab=workflows", replace: true }) }), _jsx(Route, { path: "/workflows/:id", element: _jsx(WorkflowDetailPage, {}) }), _jsx(Route, { path: "/tasks/workflows/:id", element: _jsx(WorkflowDetailPage, {}) }), _jsx(Route, { path: "/manage", element: _jsx(Suspense, { fallback: _jsx("div", { className: "p-6", children: "\u6B63\u5728\u52A0\u8F7D AI \u7BA1\u7406\u4E2D\u5FC3\u2026" }), children: _jsx(AIManagementPage, {}) }) }), _jsx(Route, { path: "/evaluations", element: _jsx(Navigate, { to: "/manage", replace: true }) }), _jsx(Route, { path: "/insights", element: _jsx(Suspense, { fallback: _jsx("div", { className: "p-6", children: "\u6B63\u5728\u52A0\u8F7D\u4E3B\u52A8\u6D1E\u5BDF\u2026" }), children: _jsx(InsightCenterPage, {}) }) }), _jsx(Route, { path: "/memories", element: _jsx(Suspense, { fallback: _jsx("div", { className: "p-6", children: "\u6B63\u5728\u52A0\u8F7D\u8BB0\u5FC6\u7BA1\u7406\u2026" }), children: _jsx(MemorySettingsPage, {}) }) }), _jsx(Route, { path: "/materials", element: _jsx(Suspense, { fallback: _jsx("div", { className: "p-6", children: "\u6B63\u5728\u52A0\u8F7D\u7D20\u6750\u5E93\u2026" }), children: _jsx(MaterialsPage, {}) }) }), _jsx(Route, { path: "/image-generation", element: _jsx(Suspense, { fallback: _jsx("div", { className: "p-6", children: "\u6B63\u5728\u52A0\u8F7D\u56FE\u7247\u751F\u6210\u2026" }), children: _jsx(ImageGenerationPage, {}) }) }), _jsx(Route, { path: "/image-editing", element: _jsx(Suspense, { fallback: _jsx("div", { className: "p-6", children: "\u6B63\u5728\u52A0\u8F7D\u56FE\u7247\u7F16\u8F91\u2026" }), children: _jsx(ImageEditingPage, {}) }) }), _jsx(Route, { path: "/ads", element: _jsx(Suspense, { fallback: _jsx("div", { className: "p-6", children: "\u6B63\u5728\u52A0\u8F7D\u5E7F\u544A\u521B\u4F5C\u2026" }), children: _jsx(AdsPage, {}) }) }), _jsx(Route, { path: "/creative-history", element: _jsx(Suspense, { fallback: _jsx("div", { className: "p-6", children: "\u6B63\u5728\u52A0\u8F7D\u521B\u4F5C\u5386\u53F2\u2026" }), children: _jsx(CreativeHistoryPage, {}) }) }), _jsx(Route, { path: "/history", element: _jsx(Navigate, { to: "/creative-history", replace: true }) }), _jsx(Route, { path: "/", element: _jsx(Navigate, { to: "/chat", replace: true }) }), _jsx(Route, { path: "*", element: _jsx(Navigate, { to: "/chat", replace: true }) })] }) }));
}
export function App() {
    const [client] = useState(() => new QueryClient({
        defaultOptions: {
            queries: {
                retry: (n, e) => !(e instanceof ApiError && [401, 403].includes(e.status)) && !isCancel(e) && n < 1,
                refetchOnWindowFocus: false,
            },
        },
    }));
    return (_jsx(QueryClientProvider, { client: client, children: _jsx(NeorvionThemeRoot, { appName: "copilot", getPopupContainer: getPopupContainer, className: "h-full min-h-0 flex-1", children: _jsxs(BrowserRouter, { children: [_jsx(WujieRouteBridge, {}), _jsx(TenantBridge, {}), _jsx(TenantWorkspace, {})] }) }) }));
}
