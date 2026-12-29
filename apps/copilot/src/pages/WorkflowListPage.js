import { jsx as _jsx, Fragment as _Fragment, jsxs as _jsxs } from "react/jsx-runtime";
import { Button, Card, Empty, List, Skeleton, message } from 'antd';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { createWorkflow, listWorkflows } from '@/api/workflows';
import { WorkflowInputForm } from '@/components/WorkflowInputForm';
import { WorkflowStatus } from '@/components/WorkflowStatus';
import { useCopilotStore } from '@/store';
export function WorkflowListPage() {
    const tenant = useCopilotStore((s) => s.tenantId);
    const q = useQuery({
        queryKey: ['tenant', tenant, 'workflows'],
        queryFn: ({ signal }) => listWorkflows(signal),
        refetchInterval: 5000,
    });
    const qc = useQueryClient();
    const nav = useNavigate();
    const [open, setOpen] = useState(false);
    const create = async (type, input, conversation) => {
        try {
            const x = await createWorkflow(type, input, conversation);
            await qc.invalidateQueries({ queryKey: ['tenant', tenant, 'workflows'] });
            nav(`/tasks/workflows/${x.id}`);
        }
        catch (e) {
            message.error(e instanceof Error ? e.message : '创建失败');
            throw e;
        }
    };
    return (_jsxs(Card, { className: "nv-page-section", title: "\u4E1A\u52A1\u6D41\u7A0B", extra: _jsx("div", { className: "nv-actions", children: _jsx(Button, { type: "primary", onClick: () => setOpen(true), children: "\u521B\u5EFA\u5DE5\u4F5C\u6D41" }) }), children: [q.isPending ? (_jsx(Skeleton, { active: true })) : q.data?.items.length ? (_jsx(List, { dataSource: q.data.items, renderItem: (x) => (_jsx(List.Item, { actions: [
                        _jsx(Button, { onClick: () => nav(`/tasks/workflows/${x.id}`), children: "\u67E5\u770B" }, "view"),
                    ], children: _jsx(List.Item.Meta, { title: _jsxs(_Fragment, { children: [x.workflow_type, " ", _jsx(WorkflowStatus, { value: x.status })] }), description: `#${x.id} · 当前步骤 ${x.current_step}` }) })) })) : (_jsx(Empty, { description: "\u6682\u65E0\u5DE5\u4F5C\u6D41" })), _jsx(WorkflowInputForm, { open: open, onClose: () => setOpen(false), onSubmit: create })] }));
}
