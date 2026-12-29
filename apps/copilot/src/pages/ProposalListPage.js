import { jsx as _jsx } from "react/jsx-runtime";
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { Card, Empty, Skeleton } from 'antd';
import { listProposals } from '@/api/proposals';
import { listExecutions } from '@/api/executions';
import { ProposalCard } from '@/components/ProposalCard';
import { useCopilotStore } from '@/store';
export function ProposalListPage() {
    const tenantId = useCopilotStore((s) => s.tenantId);
    const client = useQueryClient();
    const query = useQuery({
        queryKey: ['tenant', tenantId, 'action-proposals'],
        queryFn: ({ signal }) => listProposals(signal),
        enabled: tenantId != null,
    });
    const executions = useQuery({
        queryKey: ['tenant', tenantId, 'action-executions'],
        queryFn: ({ signal }) => listExecutions(signal),
        enabled: tenantId != null,
    });
    return (_jsx(Card, { className: "nv-page-section", title: "\u4E1A\u52A1\u8349\u7A3F", extra: _jsx("span", { style: { color: 'var(--nv-text-secondary)', fontSize: 13 }, children: "\u8349\u7A3F\u672C\u8EAB\u4E0D\u4F1A\u5199\u5165 ERP\uFF1B\u53EA\u6709\u4EBA\u5DE5\u786E\u8BA4\u3001\u5FC5\u8981\u5BA1\u6279\u548C\u6700\u7EC8\u590D\u6838\u901A\u8FC7\u540E\u624D\u521B\u5EFA ERP \u8349\u7A3F\u5355\u636E\u3002" }), children: query.isPending ? (_jsx(Skeleton, { active: true })) : query.data?.items.length ? (_jsx("div", { className: "nv-stack", children: query.data.items.map((item) => (_jsx(ProposalCard, { value: item, initialExecution: executions.data?.items.find((entry) => entry.proposal_id === item.id && entry.proposal_revision === item.current_revision), onChanged: () => void Promise.all([
                    client.invalidateQueries({ queryKey: ['tenant', tenantId, 'action-proposals'] }),
                    client.invalidateQueries({ queryKey: ['tenant', tenantId, 'action-executions'] }),
                ]) }, item.id))) })) : (_jsx(Empty, { description: "\u6682\u65E0\u4E1A\u52A1\u8349\u7A3F" })) }));
}
