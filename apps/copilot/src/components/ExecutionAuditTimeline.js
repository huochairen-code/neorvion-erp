import { jsx as _jsx, jsxs as _jsxs } from "react/jsx-runtime";
import { Timeline } from 'antd';
import { useQuery } from '@tanstack/react-query';
import { listExecutionAudit } from '@/api/executions';
export function ExecutionAuditTimeline({ executionId }) {
    const query = useQuery({ queryKey: ['execution-audit', executionId], queryFn: ({ signal }) => listExecutionAudit(executionId, signal) });
    return _jsx(Timeline, { items: (query.data?.items ?? []).map(x => ({ children: _jsxs("div", { children: [_jsx("b", { children: x.event_type }), " \u00B7 ", x.outcome, _jsx("div", { className: "text-xs text-[#94A3B8]", children: new Date(x.created_at).toLocaleString() })] }) })) });
}
