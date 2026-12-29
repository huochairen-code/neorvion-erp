import { jsx as _jsx, Fragment as _Fragment, jsxs as _jsxs } from "react/jsx-runtime";
import { useQuery } from '@tanstack/react-query';
import { Result, Spin } from 'antd';
import { PanelLeftOpen } from 'lucide-react';
import { useEffect, useState } from 'react';
import { Outlet } from 'react-router-dom';
import { api, unwrap } from '@/api/client';
import { Sidebar } from '@/components/Sidebar';
import { ModelStatusBanner } from '@/components/ModelStatusBanner';
import { useCopilotStore } from '@/store';
export function WorkbenchLayout() {
    const tenantId = useCopilotStore((s) => s.tenantId);
    const collapsed = useCopilotStore((s) => s.sidebarCollapsed);
    const setCollapsed = useCopilotStore((s) => s.setSidebarCollapsed);
    const [narrow, setNarrow] = useState(() => window.matchMedia('(max-width: 900px)').matches);
    const [mobileOpen, setMobileOpen] = useState(false);
    const permission = useQuery({
        queryKey: ['tenant', tenantId, 'copilot-me'],
        queryFn: ({ signal }) => unwrap(api.get('/api/v1/me', { signal })),
        enabled: tenantId != null,
    });
    useEffect(() => {
        const media = window.matchMedia('(max-width: 900px)');
        const onChange = () => {
            setNarrow(media.matches);
            if (media.matches)
                setMobileOpen(false);
        };
        media.addEventListener('change', onChange);
        return () => media.removeEventListener('change', onChange);
    }, []);
    if (tenantId == null) {
        return _jsx(Result, { status: "warning", title: "\u7F3A\u5C11\u4F01\u4E1A\u4E0A\u4E0B\u6587", subTitle: "\u8BF7\u4ECE\u4E3B\u5E94\u7528\u6253\u5F00 ERP Copilot" });
    }
    if (permission.isPending) {
        return (_jsx("div", { className: "flex h-full items-center justify-center bg-[var(--nv-bg-layout)]", children: _jsx(Spin, {}) }));
    }
    if (permission.isError) {
        return (_jsx(Result, { status: "error", title: "Copilot \u670D\u52A1\u4E0D\u53EF\u7528", subTitle: permission.error instanceof Error ? permission.error.message : '无法加载身份与权限' }));
    }
    if (!permission.data?.permissions.includes('copilot:use')) {
        return _jsx(Result, { status: "403", title: "\u65E0\u6743\u9650", subTitle: "\u5F53\u524D\u4F01\u4E1A\u8EAB\u4EFD\u7F3A\u5C11 copilot:use \u6743\u9650" });
    }
    const hideSidebar = narrow && !mobileOpen;
    return (_jsxs("div", { className: "relative flex h-full min-h-0 bg-[var(--nv-bg-layout)]", children: [hideSidebar ? null : (_jsxs(_Fragment, { children: [narrow ? (_jsx("button", { type: "button", className: "absolute inset-0 z-20 bg-[var(--nv-overlay)]", "aria-label": "\u5173\u95ED\u5BFC\u822A", onClick: () => setMobileOpen(false) })) : null, _jsx("div", { className: narrow ? 'absolute inset-y-0 left-0 z-30' : 'relative z-10', children: _jsx(Sidebar, { collapsed: !narrow && collapsed, narrow: narrow, permissions: permission.data?.permissions ?? [], onToggle: () => (narrow ? setMobileOpen(false) : setCollapsed((value) => !value)), onNavigate: narrow ? () => setMobileOpen(false) : undefined }) })] })), _jsxs("main", { className: "relative flex min-w-0 flex-1 flex-col", children: [hideSidebar ? (_jsx("button", { type: "button", onClick: () => setMobileOpen(true), className: "absolute left-4 top-4 z-10 flex h-10 w-10 items-center justify-center rounded-[var(--nv-radius-control)] border border-[color:var(--nv-border)] bg-[var(--nv-bg-container)] text-[color:var(--nv-text-secondary)] ", "aria-label": "\u6253\u5F00\u5BFC\u822A", children: _jsx(PanelLeftOpen, { size: 18 }) })) : null, _jsx(ModelStatusBanner, {}), _jsx("div", { className: "min-h-0 flex-1", children: _jsx(Outlet, {}) })] })] }));
}
