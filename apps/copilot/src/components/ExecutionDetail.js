import { jsx as _jsx, Fragment as _Fragment, jsxs as _jsxs } from "react/jsx-runtime";
import { Button, Descriptions, Modal, message } from 'antd';
import { useQuery } from '@tanstack/react-query';
import { useState } from 'react';
import { executeApproved, getExecution, reconcileExecution } from '@/api/executions';
import { ExecutionAuditTimeline } from './ExecutionAuditTimeline';
import { ExecutionStatus } from './ExecutionStatus';
export function ExecutionDetail({ id, open, onClose }) {
    const [busy, setBusy] = useState(false);
    const query = useQuery({ queryKey: ['execution', id], queryFn: ({ signal }) => getExecution(id, signal), enabled: open, refetchInterval: (q) => ['PENDING_CONFIRMATION', 'WAITING_APPROVAL', 'APPROVED', 'EXECUTING', 'UNKNOWN', 'RECONCILING'].includes(q.state.data?.status ?? '') ? 3000 : false });
    const run = async (work, success) => { setBusy(true); try {
        await work();
        await query.refetch();
        message.success(success);
    }
    catch (error) {
        message.error(error instanceof Error ? error.message : '操作失败');
    }
    finally {
        setBusy(false);
    } };
    const x = query.data;
    return _jsx(Modal, { width: 720, open: open, onCancel: onClose, footer: null, title: `执行 #${id}`, destroyOnHidden: true, children: x && _jsxs(_Fragment, { children: [_jsx(Descriptions, { column: 1, bordered: true, size: "small", items: [{ key: 'status', label: '状态', children: _jsx(ExecutionStatus, { value: x.status }) }, { key: 'revision', label: 'Proposal 版本', children: x.proposal_revision }, { key: 'resource', label: 'ERP 单据', children: x.erp_resource_no ?? x.erp_resource_id ?? '尚未确定' }] }), x.status === 'APPROVED' && _jsx(Button, { type: "primary", danger: true, className: "mt-3", loading: busy, onClick: () => void run(() => executeApproved(x), '已提交 ERP 执行'), children: "\u6267\u884C\u5DF2\u6279\u51C6\u52A8\u4F5C" }), x.status === 'UNKNOWN' && _jsx(Button, { className: "mt-3", loading: busy, onClick: () => void run(() => reconcileExecution(id), '对账已完成'), children: "\u7ACB\u5373\u5BF9\u8D26" }), _jsx("div", { className: "mt-5", children: _jsx(ExecutionAuditTimeline, { executionId: id }) })] }) });
}
