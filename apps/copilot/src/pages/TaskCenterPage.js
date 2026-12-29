import { jsx as _jsx, jsxs as _jsxs, Fragment as _Fragment } from "react/jsx-runtime";
import { useQuery } from '@tanstack/react-query';
import { Alert, Button, Card, Empty, Segmented, Statistic, Table, Tag } from 'antd';
import { useMemo, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { listExecutions } from '@/api/executions';
import { listProposals } from '@/api/proposals';
import { listWorkflows } from '@/api/workflows';
import { ExecutionDetail } from '@/components/ExecutionDetail';
import { ExecutionStatus } from '@/components/ExecutionStatus';
import { ApprovalListPage } from '@/pages/ApprovalListPage';
import { ProposalListPage } from '@/pages/ProposalListPage';
import { WorkflowListPage } from '@/pages/WorkflowListPage';
import { useCopilotStore } from '@/store';
const TAB_KEYS = new Set([
    'all',
    'pending',
    'drafts',
    'approvals',
    'executions',
    'workflows',
]);
export default function TaskCenterPage() {
    const tenantId = useCopilotStore((s) => s.tenantId);
    const [params, setParams] = useSearchParams();
    const requestedTab = params.get('tab');
    const tab = requestedTab && TAB_KEYS.has(requestedTab) ? requestedTab : 'all';
    const proposals = useQuery({
        queryKey: ['tenant', tenantId, 'action-proposals'],
        queryFn: ({ signal }) => listProposals(signal),
        enabled: tenantId != null,
    });
    const executions = useQuery({
        queryKey: ['tenant', tenantId, 'action-executions'],
        queryFn: ({ signal }) => listExecutions(signal),
        enabled: tenantId != null,
    });
    const workflows = useQuery({
        queryKey: ['tenant', tenantId, 'workflows'],
        queryFn: ({ signal }) => listWorkflows(signal),
        enabled: tenantId != null,
    });
    const [executionId, setExecutionId] = useState();
    const rows = useMemo(() => [
        ...(proposals.data?.items ?? []).map((x) => ({
            key: `proposal-${x.id}`,
            id: x.id,
            title: `业务草稿 #${x.id}`,
            type: x.action_type,
            source: '业务草稿',
            status: x.status,
            updated_at: x.updated_at,
            action: 'draft',
        })),
        ...(executions.data?.items ?? []).map((x) => ({
            key: `execution-${x.id}`,
            id: x.id,
            title: `执行任务 #${x.id}`,
            type: x.action_type,
            source: '审批与执行',
            status: x.status,
            updated_at: x.updated_at,
            action: 'execution',
        })),
        ...(workflows.data?.items ?? []).map((x) => ({
            key: `workflow-${x.id}`,
            id: x.id,
            title: `业务流程 #${x.id}`,
            type: x.workflow_type,
            source: '业务流程',
            status: x.status,
            updated_at: x.updated_at,
            action: 'workflow',
        })),
    ].sort((a, b) => b.updated_at.localeCompare(a.updated_at)), [executions.data?.items, proposals.data?.items, workflows.data?.items]);
    const switchTab = (value) => setParams(value === 'all' ? {} : { tab: String(value) });
    return (_jsx("div", { className: "nv-page-body copilot-scroll", children: _jsxs("section", { className: "nv-page", children: [_jsx("header", { className: "nv-page-header", children: _jsxs("div", { children: [_jsx("h1", { children: "\u6211\u7684\u4EFB\u52A1" }), _jsx("p", { children: "\u5728\u4E00\u4E2A\u5DE5\u4F5C\u533A\u67E5\u770B\u8349\u7A3F\u3001\u5BA1\u6279\u6267\u884C\u4E0E\u4E1A\u52A1\u6D41\u7A0B\uFF1B\u5E95\u5C42\u4ECD\u4F7F\u7528\u539F V5\u2013V7 \u72B6\u6001\u673A\u3002" })] }) }), _jsx(Segmented, { block: true, value: tab, onChange: switchTab, options: [
                        { label: '全部任务', value: 'all' },
                        { label: '待我处理', value: 'pending' },
                        { label: '业务草稿', value: 'drafts' },
                        { label: '审批任务', value: 'approvals' },
                        { label: '执行记录', value: 'executions' },
                        { label: '流程进度', value: 'workflows' },
                    ] }), tab === 'all' ? (_jsxs(_Fragment, { children: [_jsxs("div", { className: "nv-stat-grid", children: [_jsx(Card, { className: "nv-page-section", children: _jsx(Statistic, { title: "\u4E1A\u52A1\u8349\u7A3F", value: proposals.data?.total ?? 0 }) }), _jsx(Card, { className: "nv-page-section", children: _jsx(Statistic, { title: "\u5BA1\u6279\u4E0E\u6267\u884C", value: executions.data?.total ?? 0 }) }), _jsx(Card, { className: "nv-page-section", children: _jsx(Statistic, { title: "\u4E1A\u52A1\u6D41\u7A0B", value: workflows.data?.total ?? 0 }) })] }), _jsx(Alert, { type: "info", showIcon: true, message: "\u8DE8\u6A21\u5757\u6C47\u603B\u8BF4\u660E", description: "\u5217\u8868\u805A\u5408\u5404\u6765\u6E90\u5F53\u524D\u5DF2\u52A0\u8F7D\u7ED3\u679C\uFF0C\u7528\u4E8E\u5DE5\u4F5C\u6982\u89C8\uFF1B\u5404\u6A21\u5757\u4FDD\u6301\u72EC\u7ACB\u5206\u9875\u4E0E\u72B6\u6001\uFF0C\u4E0D\u5BA3\u79F0\u5168\u5C40\u7CBE\u786E\u5206\u9875\u3002" }), rows.length ? (_jsx(Card, { className: "nv-page-section", children: _jsx(Table, { size: "middle", scroll: { x: 960 }, rowKey: "key", dataSource: rows, pagination: { pageSize: 12 }, columns: [
                                    { title: '任务', dataIndex: 'title' },
                                    { title: '类型', dataIndex: 'type', ellipsis: true },
                                    { title: '来源', dataIndex: 'source' },
                                    { title: '状态', dataIndex: 'status', render: (x) => _jsx(Tag, { children: x }) },
                                    {
                                        title: '更新时间',
                                        dataIndex: 'updated_at',
                                        render: (x) => new Date(x).toLocaleString(),
                                    },
                                    {
                                        title: '操作',
                                        render: (_, x) => (_jsx(Button, { size: "small", onClick: () => x.action === 'execution'
                                                ? setExecutionId(x.id)
                                                : switchTab(x.action === 'draft' ? 'drafts' : 'workflows'), children: "\u67E5\u770B" })),
                                    },
                                ] }) })) : (_jsx(Empty, { description: "\u6682\u65E0\u4EFB\u52A1" }))] })) : tab === 'pending' || tab === 'approvals' ? (_jsx(ApprovalListPage, {})) : tab === 'drafts' ? (_jsx(ProposalListPage, {})) : tab === 'executions' ? (_jsx(ExecutionListPanel, { rows: executions.data?.items ?? [], onOpen: setExecutionId })) : (_jsx(WorkflowListPage, {})), executionId ? (_jsx(ExecutionDetail, { id: executionId, open: true, onClose: () => setExecutionId(undefined) })) : null] }) }));
}
function ExecutionListPanel({ rows, onOpen, }) {
    return (_jsx(Card, { title: "\u6267\u884C\u8BB0\u5F55", className: "nv-page-section", children: rows.length ? (_jsx(Table, { size: "middle", scroll: { x: 720 }, rowKey: "id", dataSource: rows, pagination: { pageSize: 12 }, columns: [
                { title: '执行', render: (_, x) => `#${x.id}` },
                { title: '业务类型', dataIndex: 'action_type' },
                { title: '状态', dataIndex: 'status', render: (x) => _jsx(ExecutionStatus, { value: x }) },
                { title: 'ERP 单据', render: (_, x) => x.erp_resource_no ?? x.erp_resource_id ?? '-' },
                {
                    title: '操作',
                    render: (_, x) => (_jsx("div", { className: "nv-actions", children: _jsx(Button, { size: "small", onClick: () => onOpen(x.id), children: "\u7ED3\u679C\u4E0E\u5BA1\u8BA1" }) })),
                },
            ] })) : (_jsx(Empty, { description: "\u6682\u65E0\u6267\u884C\u8BB0\u5F55" })) }));
}
