import { jsx as _jsx, jsxs as _jsxs, Fragment as _Fragment } from "react/jsx-runtime";
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { App, Input, Skeleton } from 'antd';
import { BellRing, Bot, Brain, BriefcaseBusiness, ChartNoAxesCombined, History, ImagePlay, Images, PencilRuler, Sparkles, PanelLeftClose, PanelLeftOpen, Pencil, Plus, Search, Trash2, } from 'lucide-react';
import { useMemo, useState } from 'react';
import { NavLink, useLocation, useNavigate } from 'react-router-dom';
import { createConversation, deleteConversation, listConversations, renameConversation, } from '@/api/conversations';
import { ThemeSettingsTrigger } from '@neorvion/theme';
import { BrandMark } from '@/components/BrandMark';
import { useCopilotStore } from '@/store';
const NAV_GROUPS = [
    {
        label: '智能工作空间',
        items: [
            { to: '/chat', label: 'ERP 智能助手', icon: Bot },
            { to: '/insights', label: '业务洞察', icon: BellRing, permission: 'copilot:insight:read' },
            { to: '/tasks', label: '我的任务', icon: BriefcaseBusiness },
            { to: '/memories', label: '记忆管理', icon: Brain },
        ],
    },
    {
        label: 'AI 创作',
        items: [
            { to: '/materials', label: '素材管理', icon: Images, permission: 'copilot:material:read' },
            { to: '/image-generation', label: '图片生成', icon: Sparkles, permission: 'copilot:creative:read' },
            { to: '/image-editing', label: '图片编辑', icon: PencilRuler, permission: 'copilot:creative:read' },
            { to: '/ads', label: '广告创作', icon: ImagePlay, permission: 'copilot:advertising:read' },
            { to: '/creative-history', label: '创作历史', icon: History, permission: 'copilot:creative:read' },
        ],
    },
    {
        label: '管理与开发',
        items: [
            {
                to: '/manage',
                label: 'AI 管理中心',
                icon: ChartNoAxesCombined,
                permissions: ['copilot:evaluation:read', 'copilot:governance:read'],
            },
        ],
    },
];
export function Sidebar({ collapsed, permissions, onToggle, onNavigate, }) {
    const { modal } = App.useApp();
    const query = useQueryClient();
    const navigate = useNavigate();
    const location = useLocation();
    const tenantId = useCopilotStore((s) => s.tenantId);
    const selectedId = useCopilotStore((s) => s.selectedId);
    const setSelectedId = useCopilotStore((s) => s.setSelectedId);
    const [keyword, setKeyword] = useState('');
    const [pageSize, setPageSize] = useState(20);
    const chatActive = location.pathname === '/chat' || location.pathname.startsWith('/chat/');
    const conversations = useQuery({
        queryKey: ['tenant', tenantId, 'copilot-conversations', pageSize],
        queryFn: ({ signal }) => listConversations(signal, { page: 1, page_size: pageSize }),
        enabled: tenantId != null && chatActive,
    });
    const create = useMutation({
        mutationFn: () => createConversation(),
        onSuccess: (row) => {
            void query.invalidateQueries({ queryKey: ['tenant', tenantId, 'copilot-conversations'] });
            navigate(`/chat/${row.id}`);
            onNavigate?.();
        },
    });
    const visible = useMemo(() => {
        const list = conversations.data?.items ?? [];
        const q = keyword.trim().toLowerCase();
        return q ? list.filter((item) => item.title.toLowerCase().includes(q)) : list;
    }, [conversations.data?.items, keyword]);
    const loaded = conversations.data?.items.length ?? 0;
    const hasMore = (conversations.data?.total ?? 0) > loaded && pageSize < 100 && !keyword.trim();
    const openConversation = (id) => {
        if (location.pathname !== `/chat/${id}`) {
            navigate(`/chat/${id}`);
        }
        else {
            setSelectedId(id);
        }
        onNavigate?.();
    };
    const rename = async (id, title) => {
        await renameConversation(id, title);
        void query.invalidateQueries({ queryKey: ['tenant', tenantId, 'copilot-conversations'] });
    };
    const remove = async (id) => {
        await deleteConversation(id);
        if (selectedId === id)
            setSelectedId(null);
        void query.invalidateQueries({ queryKey: ['tenant', tenantId, 'copilot-conversations'] });
    };
    return (_jsxs("aside", { className: `copilot-sidebar flex h-full min-h-0 flex-col border-r border-[color:var(--nv-border)] transition-[width] duration-200 ${collapsed ? 'w-[56px]' : 'w-[var(--nv-sidebar-width)]'}`, children: [_jsxs("div", { className: `flex items-center gap-3 px-3 py-3 ${collapsed ? 'justify-center' : ''}`, children: [_jsx(BrandMark, { size: 36 }), collapsed ? null : (_jsxs("div", { className: "min-w-0", children: [_jsx("div", { className: "truncate text-sm font-semibold text-[color:var(--nv-text-primary)]", children: "Neorvion AI" }), _jsx("div", { className: "truncate text-xs text-[color:var(--nv-text-secondary)]", children: "\u4F01\u4E1A\u667A\u80FD\u5DE5\u4F5C\u53F0" })] }))] }), _jsx("nav", { className: "copilot-module-nav", "aria-label": "\u5168\u5C40\u6A21\u5757\u5BFC\u822A", children: NAV_GROUPS.map((group) => {
                    const items = group.items.filter((item) => (!('permission' in item) && !('permissions' in item)) ||
                        ('permission' in item && permissions.includes(item.permission)) ||
                        ('permissions' in item &&
                            item.permissions.some((code) => permissions.includes(code))));
                    if (!items.length)
                        return null;
                    return (_jsxs("div", { children: [collapsed ? null : (_jsx("div", { className: "mb-1 px-2 text-[11px] font-medium uppercase tracking-wider text-[color:var(--nv-text-secondary)]", children: group.label })), _jsx("div", { className: "copilot-module-items", children: items.map((item) => (_jsxs(NavLink, { to: item.to, onClick: onNavigate, className: ({ isActive }) => `flex items-center gap-2 rounded-[var(--nv-radius-control)] px-2 text-sm copilot-menu-item transition ${isActive
                                        ? 'bg-[var(--nv-bg-selected)] font-medium text-[color:var(--nv-primary)]'
                                        : 'text-[color:var(--nv-text-secondary)] hover:bg-[var(--nv-bg-hover)]'} ${collapsed ? 'justify-center px-0' : ''}`, title: item.label, children: [_jsx(item.icon, { size: 18 }), collapsed ? null : (_jsxs("span", { className: "flex min-w-0 flex-1 items-center justify-between gap-2", children: [_jsx("span", { className: "truncate", children: item.label }), 'comingSoon' in item && item.comingSoon ? (_jsx("span", { className: "rounded-[var(--nv-radius-control)] bg-[var(--nv-bg-hover)] px-2 py-0.5 text-[10px] text-[color:var(--nv-text-secondary)]", children: "\u5373\u5C06\u4E0A\u7EBF" })) : null] }))] }, item.to))) })] }, group.label));
                }) }), chatActive ? (_jsxs(_Fragment, { children: [_jsx("div", { className: "mx-4 my-3 h-px bg-[var(--nv-border)]" }), collapsed ? (_jsx("div", { className: "flex justify-center px-3", children: _jsx("button", { type: "button", title: "\u65B0\u5EFA\u5BF9\u8BDD", onClick: () => create.mutate(), disabled: create.isPending, className: "copilot-accent-btn h-10 w-10 rounded-[var(--nv-radius-control)]", style: {
                                color: 'var(--nv-primary-text)',
                                background: 'var(--nv-primary)',
                            }, children: _jsx(Plus, { size: 18 }) }) })) : (_jsxs("div", { className: "px-3", children: [_jsxs("button", { type: "button", onClick: () => create.mutate(), disabled: create.isPending, className: "copilot-accent-btn w-full rounded-[var(--nv-radius-control)] px-3 py-2.5 text-sm font-medium", style: {
                                    color: 'var(--nv-primary-text)',
                                    background: 'var(--nv-primary)',
                                }, children: [_jsx(Plus, { size: 16 }), "\u65B0\u5EFA\u5BF9\u8BDD"] }), _jsxs("label", { className: "mt-3 flex items-center gap-2 rounded-[var(--nv-radius-control)] border border-[color:var(--nv-border)] bg-[var(--nv-bg-layout)] px-3 py-2 text-[color:var(--nv-text-disabled)]", children: [_jsx(Search, { size: 14 }), _jsx("input", { value: keyword, onChange: (event) => setKeyword(event.target.value), placeholder: "\u641C\u7D22\u4F1A\u8BDD", className: "w-full bg-transparent text-sm text-[color:var(--nv-text-primary)] outline-none placeholder:text-[color:var(--nv-text-disabled)]" })] })] })), _jsxs("div", { className: "copilot-scroll mt-3 min-h-0 flex-1 overflow-y-auto px-2", children: [collapsed ? null : conversations.isPending ? (_jsx("div", { className: "space-y-2 px-2", children: _jsx(Skeleton, { active: true, paragraph: { rows: 6 }, title: false }) })) : visible.length === 0 ? (_jsx("div", { className: "px-3 py-8 text-center text-xs text-[color:var(--nv-text-disabled)]", children: "\u6682\u65E0\u4F1A\u8BDD" })) : (visible.map((item) => (_jsxs("div", { className: `group mb-1 flex h-9 cursor-pointer items-center rounded-[var(--nv-radius-control)] px-2 transition ${selectedId === item.id
                                    ? 'bg-[var(--nv-bg-selected)] text-[color:var(--nv-primary)]'
                                    : 'text-[color:var(--nv-text-primary)] hover:bg-[var(--nv-bg-hover)]'}`, onClick: () => openConversation(item.id), children: [_jsx("div", { className: "min-w-0 flex-1 truncate px-1 text-sm leading-5", children: item.title }), _jsx("button", { type: "button", className: "flex h-6 w-6 shrink-0 items-center justify-center rounded-[var(--nv-radius-control)] text-[color:var(--nv-text-disabled)] opacity-0 transition hover:bg-[var(--nv-bg-container)] hover:text-[color:var(--nv-primary)] group-hover:opacity-100", onClick: (event) => {
                                            event.stopPropagation();
                                            let value = item.title;
                                            modal.confirm({
                                                title: '重命名会话',
                                                content: (_jsx(Input, { defaultValue: value, onChange: (x) => (value = x.target.value) })),
                                                onOk: () => rename(item.id, value),
                                            });
                                        }, "aria-label": "\u91CD\u547D\u540D", children: _jsx(Pencil, { size: 14 }) }), _jsx("button", { type: "button", className: "flex h-6 w-6 shrink-0 items-center justify-center rounded-[var(--nv-radius-control)] text-[color:var(--nv-text-disabled)] opacity-0 transition hover:bg-[var(--nv-bg-container)] hover:text-rose-500 group-hover:opacity-100", onClick: (event) => {
                                            event.stopPropagation();
                                            modal.confirm({ title: '删除会话？', onOk: () => remove(item.id) });
                                        }, "aria-label": "\u5220\u9664", children: _jsx(Trash2, { size: 14 }) })] }, item.id)))), collapsed || !hasMore ? null : (_jsx("button", { type: "button", className: "mb-3 w-full py-2 text-xs text-[color:var(--nv-primary)] hover:underline", onClick: () => setPageSize((value) => Math.min(100, value + 20)), children: "\u52A0\u8F7D\u66F4\u591A" }))] })] })) : (_jsx("div", { className: "min-h-4 flex-1" })), _jsxs("div", { className: `border-t border-[color:var(--nv-border)] p-3 ${collapsed ? 'flex justify-center' : ''}`, children: [collapsed ? null : (_jsx("div", { className: "mb-2 px-1 text-[11px] leading-5 text-[color:var(--nv-text-disabled)]", children: "Neorvion AI \u5DE5\u4F5C\u53F0 \u00B7 \u8349\u7A3F\u4E0D\u4F1A\u81EA\u52A8\u6267\u884C" })), _jsx("div", { className: `mb-2 ${collapsed ? 'flex justify-center' : ''}`, children: _jsx(ThemeSettingsTrigger, { variant: collapsed ? 'icon' : 'button' }) }), _jsx("button", { type: "button", onClick: onToggle, className: "flex h-9 w-full items-center justify-center gap-2 rounded-[var(--nv-radius-control)] text-[color:var(--nv-text-secondary)] transition hover:bg-[var(--nv-bg-hover)]", "aria-label": collapsed ? '展开侧边栏' : '收起侧边栏', children: collapsed ? _jsx(PanelLeftOpen, { size: 18 }) : _jsx(PanelLeftClose, { size: 18 }) })] })] }));
}
