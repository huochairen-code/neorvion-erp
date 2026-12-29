import { jsxs as _jsxs, jsx as _jsx } from "react/jsx-runtime";
import { useQuery } from '@tanstack/react-query';
import { Timeline } from 'antd';
import { listProposalRevisions } from '@/api/proposals';
export function RevisionHistory({ proposalId }) {
    const query = useQuery({ queryKey: ['proposal-revisions', proposalId], queryFn: ({ signal }) => listProposalRevisions(proposalId, signal) });
    return _jsx(Timeline, { pending: query.isPending ? '加载中' : undefined, items: (query.data?.items ?? []).map((item) => ({
            children: _jsxs("div", { children: [_jsxs("div", { className: "font-medium", children: ["\u7248\u672C ", item.revision] }), _jsx("div", { className: "text-xs text-[#94A3B8]", children: new Date(item.created_at).toLocaleString() })] }),
        })) });
}
