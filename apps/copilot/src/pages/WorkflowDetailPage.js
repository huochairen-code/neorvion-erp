import { jsx as _jsx, jsxs as _jsxs } from "react/jsx-runtime";
import { Button, Card, Descriptions, Skeleton, message } from 'antd';
import { useQuery } from '@tanstack/react-query';
import { useState } from 'react';
import { useNavigate, useParams } from 'react-router-dom';
import { cancelWorkflow, getWorkflow, resumeWorkflow, retryWorkflow } from '@/api/workflows';
import { WorkflowRecoveryPanel } from '@/components/WorkflowRecoveryPanel';
import { WorkflowStatus } from '@/components/WorkflowStatus';
import { WorkflowStepCard } from '@/components/WorkflowStepCard';
import { WorkflowTimeline } from '@/components/WorkflowTimeline';
export function WorkflowDetailPage() {
    const id = Number(useParams().id);
    const nav = useNavigate();
    const [busy, setBusy] = useState(false);
    const q = useQuery({
        queryKey: ['workflow', id],
        queryFn: ({ signal }) => getWorkflow(id, signal),
        enabled: Number.isInteger(id) && id > 0,
        refetchInterval: (x) => ['RUNNING', 'QUEUED', 'RECONCILING'].includes(x.state.data?.status ?? '') ? 3000 : false,
    });
    const x = q.data;
    const run = async (work) => {
        setBusy(true);
        try {
            await work();
            await q.refetch();
        }
        catch (e) {
            message.error(e instanceof Error ? e.message : '操作失败');
        }
        finally {
            setBusy(false);
        }
    };
    if (q.isPending)
        return (_jsx("div", { className: "nv-page-body copilot-scroll", children: _jsx("section", { className: "nv-page", children: _jsx(Card, { className: "nv-page-section", children: _jsx(Skeleton, { active: true }) }) }) }));
    if (!x)
        return (_jsx("div", { className: "nv-page-body copilot-scroll", children: _jsx("section", { className: "nv-page", children: _jsx("header", { className: "nv-page-header", children: _jsxs("div", { children: [_jsx("h1", { children: "\u5DE5\u4F5C\u6D41\u8BE6\u60C5" }), _jsx("p", { children: "\u5DE5\u4F5C\u6D41\u4E0D\u5B58\u5728\u3002" })] }) }) }) }));
    return (_jsx("div", { className: "nv-page-body copilot-scroll", children: _jsxs("section", { className: "nv-page", children: [_jsxs("header", { className: "nv-page-header", children: [_jsxs("div", { children: [_jsxs("h1", { children: ["Workflow #", x.id] }), _jsx("p", { children: "\u786E\u5B9A\u6027\u6B65\u9AA4\u3001\u4EBA\u5DE5\u7B49\u5F85\u548C V6 \u53D7\u63A7\u6267\u884C\u3002" })] }), _jsxs("div", { className: "nv-actions", children: [_jsx(WorkflowStatus, { value: x.status }), _jsx(Button, { onClick: () => nav('/tasks?tab=workflows'), children: "\u8FD4\u56DE\u6211\u7684\u4EFB\u52A1" })] })] }), _jsx(Card, { className: "nv-page-section", children: _jsx(Descriptions, { bordered: true, column: 1, items: [
                            { key: 'type', label: '类型', children: x.workflow_type },
                            { key: 'step', label: '当前步骤', children: x.current_step },
                            { key: 'proposal', label: 'Proposal', children: x.proposal_id ?? '—' },
                            { key: 'execution', label: 'Execution', children: x.execution_id ?? '—' },
                            {
                                key: 'result',
                                label: '安全结果摘要',
                                children: (_jsx("pre", { className: "nv-code-plain", children: JSON.stringify(x.result_summary, null, 2) })),
                            },
                        ] }) }), _jsx(Card, { title: "\u6062\u590D\u4E0E\u4EBA\u5DE5\u8F93\u5165", className: "nv-page-section", children: _jsx(WorkflowRecoveryPanel, { value: x, busy: busy, onResume: (v) => void run(() => resumeWorkflow(id, v)), onRetry: () => void run(() => retryWorkflow(id)), onCancel: () => void run(() => cancelWorkflow(id)) }) }), _jsx(Card, { title: "\u6B65\u9AA4", className: "nv-page-section", children: _jsx("div", { className: "nv-stat-grid", children: x.steps.map((s) => (_jsx(WorkflowStepCard, { value: s }, s.id))) }) }), _jsx(Card, { title: "\u4E8B\u4EF6", className: "nv-page-section", children: _jsx(WorkflowTimeline, { items: x.events }) })] }) }));
}
