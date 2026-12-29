import { jsx as _jsx, Fragment as _Fragment, jsxs as _jsxs } from "react/jsx-runtime";
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { Button, Card, Empty, List, Result, Skeleton, Tag } from 'antd';
import { useState } from 'react';
import { listApprovals } from '@/api/executions';
import { getCurrentIdentity } from '@/api/proposals';
import { ApprovalDetail } from '@/components/ApprovalDetail';
import { useCopilotStore } from '@/store';
export function ApprovalListPage() {
    const tenantId = useCopilotStore((s) => s.tenantId);
    const qc = useQueryClient();
    const [selected, setSelected] = useState(null);
    const identity = useQuery({
        queryKey: ['tenant', tenantId, 'copilot-current-identity'],
        queryFn: ({ signal }) => getCurrentIdentity(signal),
    });
    const allowed = identity.data?.permissions.includes('copilot:approve') ?? false;
    const query = useQuery({
        queryKey: ['tenant', tenantId, 'action-approvals'],
        queryFn: ({ signal }) => listApprovals(signal),
        enabled: allowed,
        refetchInterval: 5000,
    });
    if (identity.isPending) {
        return (_jsx(Card, { className: "nv-page-section", children: _jsx(Skeleton, { active: true }) }));
    }
    if (!allowed) {
        return _jsx(Result, { status: "403", title: "\u65E0\u5BA1\u6279\u6743\u9650", subTitle: "\u9700\u8981 copilot:approve \u6743\u9650" });
    }
    return (_jsxs(Card, { className: "nv-page-section", title: "\u6267\u884C\u5BA1\u6279", extra: _jsx("span", { style: { color: 'var(--nv-text-secondary)', fontSize: 13 }, children: "\u7533\u8BF7\u4EBA\u4E0E\u5BA1\u6279\u4EBA\u5FC5\u987B\u5206\u79BB\uFF1B\u6279\u51C6\u540E\u4ECD\u9700\u7533\u8BF7\u4EBA\u4EE5\u5F53\u524D\u6743\u9650\u6267\u884C\u3002" }), children: [query.data?.items.length ? (_jsx(List, { dataSource: query.data.items, renderItem: (x) => (_jsx(List.Item, { actions: [
                        _jsx(Button, { onClick: () => setSelected(x), children: "\u67E5\u770B\u5E76\u51B3\u7B56" }, "view"),
                    ], children: _jsx(List.Item.Meta, { title: _jsxs(_Fragment, { children: ["Proposal #", x.proposal_id, " ", _jsx(Tag, { children: x.status })] }), description: `申请人 ${x.applicant_user_id} · revision ${x.proposal_revision}` }) })) })) : (_jsx(Empty, { description: "\u6682\u65E0\u5BA1\u6279\u4EFB\u52A1" })), selected ? (_jsx(ApprovalDetail, { value: selected, open: true, onClose: () => setSelected(null), onChanged: () => void qc.invalidateQueries({ queryKey: ['tenant', tenantId, 'action-approvals'] }) })) : null] }));
}
