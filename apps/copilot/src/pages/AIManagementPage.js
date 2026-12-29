import { jsx as _jsx, jsxs as _jsxs } from "react/jsx-runtime";
import { KNOWLEDGE_BASENAME } from '@neorvion/shared';
import { useQuery } from '@tanstack/react-query';
import { Alert, Button, Card, Result, Space, Tabs, Typography } from 'antd';
import { DatabaseZap, Route, ShieldCheck } from 'lucide-react';
import { lazy, Suspense } from 'react';
import { useSearchParams } from 'react-router-dom';
import { getCurrentIdentity } from '@/api/proposals';
import { useCopilotStore } from '@/store';
const EvaluationCenterPage = lazy(() => import('@/pages/EvaluationCenterPage'));
const GovernanceCenterPage = lazy(() => import('@/pages/GovernanceCenterPage'));
const EcosystemManagementPage = lazy(() => import('@/pages/EcosystemManagementPage'));
const { Text, Title } = Typography;
export default function AIManagementPage() {
    const [params, setParams] = useSearchParams();
    const tab = params.get('tab') ?? 'evaluation';
    const tenantId = useCopilotStore((s) => s.tenantId);
    const identity = useQuery({
        queryKey: ['tenant', tenantId, 'copilot-current-identity'],
        queryFn: ({ signal }) => getCurrentIdentity(signal),
        enabled: tenantId != null,
    });
    if (identity.isPending)
        return _jsx(Card, { loading: true, className: "m-6" });
    const evaluationAllowed = identity.data?.permissions.includes('copilot:evaluation:read');
    const governanceAllowed = identity.data?.permissions.includes('copilot:governance:read');
    const ecosystemAllowed = identity.data?.permissions.some((code) => ['copilot:mcp:read', 'copilot:skill:read'].includes(code));
    if (!evaluationAllowed && !governanceAllowed && !ecosystemAllowed)
        return (_jsx(Result, { status: "403", title: "\u65E0\u6743\u8BBF\u95EE AI \u7BA1\u7406\u4E2D\u5FC3", subTitle: "\u9700\u8981 Agent \u8BC4\u6D4B\u3001AI \u6CBB\u7406\u3001MCP \u6216 Skill \u8BFB\u53D6\u6743\u9650" }));
    const knowledgeAllowed = Boolean(identity.data?.permissions.includes('knowledge:read'));
    const items = [
        ...(ecosystemAllowed ? [{
                key: 'ecosystem',
                label: 'MCP 与 Skills',
                children: _jsx(Suspense, { fallback: _jsx(Card, { loading: true }), children: _jsx(EcosystemManagementPage, { canMcpRead: Boolean(identity.data?.permissions.includes('copilot:mcp:read')), canMcpManage: Boolean(identity.data?.permissions.includes('copilot:mcp:manage')), canSkillRead: Boolean(identity.data?.permissions.includes('copilot:skill:read')), canSkillManage: Boolean(identity.data?.permissions.includes('copilot:skill:manage')), canSkillRun: Boolean(identity.data?.permissions.includes('copilot:skill:run')) }) }),
            }] : []),
        ...(governanceAllowed ? [{
                key: 'governance',
                label: '企业 AI 治理',
                children: _jsx(Suspense, { fallback: _jsx(Card, { loading: true }), children: _jsx(GovernanceCenterPage, { canManage: Boolean(identity.data?.permissions.includes('copilot:governance:manage')) }) }),
            }] : []),
        ...(evaluationAllowed ? [
            {
                key: 'evaluation',
                label: 'Agent 任务评测',
                children: (_jsx(Suspense, { fallback: _jsx(Card, { loading: true }), children: _jsx(EvaluationCenterPage, {}) })),
            },
        ] : []),
        ...(knowledgeAllowed
            ? [
                {
                    key: 'knowledge',
                    label: '知识检索评测',
                    children: (_jsx(Card, { children: _jsxs(Space, { direction: "vertical", size: "middle", children: [_jsx(DatabaseZap, { size: 28, style: { color: 'var(--nv-primary)' } }), _jsx(Title, { level: 4, className: "!mb-0", children: "Knowledge \u68C0\u7D22\u8BC4\u6D4B" }), _jsx(Text, { type: "secondary", children: "\u901A\u8FC7 Shell \u5DF2\u6CE8\u518C\u7684 Knowledge \u5FAE\u524D\u7AEF\u6253\u5F00\uFF0C\u7EE7\u7EED\u4F7F\u7528 Knowledge \u81EA\u8EAB\u6743\u9650\u548C\u79DF\u6237\u4E0A\u4E0B\u6587\u3002" }), _jsx(Button, { type: "primary", href: `${KNOWLEDGE_BASENAME}/datasets`, target: "_top", children: "\u8FDB\u5165\u77E5\u8BC6\u68C0\u7D22\u8BC4\u6D4B" })] }) })),
                },
            ]
            : []),
        {
            key: 'trace',
            label: '运行追踪',
            children: (_jsx(Card, { children: _jsxs(Space, { direction: "vertical", children: [_jsx(Route, { size: 28, style: { color: 'var(--nv-primary)' } }), _jsx(Title, { level: 4, className: "!mb-0", children: "Agent \u8FD0\u884C\u8FFD\u8E2A" }), _jsx(Text, { type: "secondary", children: "Trace Viewer \u4F4D\u4E8E Agent \u4EFB\u52A1\u8BC4\u6D4B\u7684 Trace \u9875\u7B7E\uFF0C\u5C55\u793A AgentRun\u3001ModelCall\u3001ToolRun \u4E0E Evidence\uFF0C\u4E0D\u5C55\u793A\u9690\u85CF\u601D\u7EF4\u8FC7\u7A0B\u3002" }), _jsx(Button, { disabled: !evaluationAllowed, onClick: () => setParams({ tab: 'evaluation' }), children: "\u6253\u5F00 Agent \u8BC4\u6D4B" })] }) })),
        },
        {
            key: 'security',
            label: '安全说明',
            children: (_jsx(Card, { children: _jsxs(Space, { direction: "vertical", children: [_jsx(ShieldCheck, { size: 28, style: { color: 'var(--nv-success)' } }), _jsx(Text, { children: "\u6240\u6709\u7BA1\u7406\u63A5\u53E3\u7EE7\u7EED\u7531\u670D\u52A1\u7AEF IAM \u6743\u9650\u548C\u79DF\u6237\u9694\u79BB\u4FDD\u62A4\uFF1B\u9690\u85CF\u83DC\u5355\u4E0D\u662F\u6388\u6743\u8FB9\u754C\u3002" })] }) })),
        },
    ];
    return (_jsx("div", { className: "nv-page-body copilot-scroll", children: _jsxs("section", { className: "nv-page", children: [_jsx("header", { className: "nv-page-header", children: _jsxs("div", { children: [_jsx("h1", { children: "AI \u7BA1\u7406\u4E2D\u5FC3" }), _jsx("p", { children: "\u9762\u5411\u6388\u6743\u7BA1\u7406\u5458\u548C\u5F00\u53D1\u6D4B\u8BD5\u4EBA\u5458\u7684\u8BC4\u6D4B\u3001\u8FD0\u884C\u8FFD\u8E2A\u4E0E\u5B89\u5168\u6CBB\u7406\u5165\u53E3\u3002" })] }) }), _jsx(Alert, { type: "info", showIcon: true, message: "\u4E24\u5957\u8BC4\u6D4B\u4FDD\u6301\u72EC\u7ACB", description: "Agent \u8BC4\u6D4B\u5173\u6CE8\u4EFB\u52A1\u3001\u5DE5\u5177\u3001\u8BC1\u636E\u4E0E\u5B89\u5168\uFF1BKnowledge \u8BC4\u6D4B\u5173\u6CE8\u68C0\u7D22\u3001\u91CD\u6392\u4E0E Recall/MRR/nDCG\u3002\u8FD9\u91CC\u53EA\u7EDF\u4E00\u5165\u53E3\uFF0C\u4E0D\u5408\u5E76\u6570\u636E\u5E93\u6216 Runner\u3002" }), _jsx(Tabs, { activeKey: items.some((item) => item.key === tab) ? tab : (ecosystemAllowed ? 'ecosystem' : governanceAllowed ? 'governance' : 'evaluation'), onChange: (value) => setParams({ tab: value }), items: items })] }) }));
}
