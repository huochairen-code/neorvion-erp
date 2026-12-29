import { jsx as _jsx, jsxs as _jsxs } from "react/jsx-runtime";
import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { Button, Modal, Tag, message } from 'antd';
import { Ban, FilePenLine, History, Play, ShieldCheck } from 'lucide-react';
import { cancelProposal, getCurrentIdentity, updateProposal, validateProposal } from '@/api/proposals';
import { confirmExecution, createConfirmation } from '@/api/executions';
import { ConfirmationDialog } from './ConfirmationDialog';
import { ExecutionDetail } from './ExecutionDetail';
import { ExecutionStatus } from './ExecutionStatus';
import { ProposalDetail } from './ProposalDetail';
import { ValidationResult } from './ValidationResult';
import { useCopilotStore } from '@/store';
const LABELS = { PURCHASE_ORDER_CREATE: '采购草稿', SALES_ORDER_CREATE: '销售订单草稿', INVENTORY_TRANSFER_CREATE: '库存调拨草稿' };
const COLORS = { READY: 'green', NEEDS_INPUT: 'orange', STALE: 'gold', CANCELLED: 'default', EXPIRED: 'default', DRAFT: 'blue' };
const PERMISSIONS = { PURCHASE_ORDER_CREATE: 'purchase:create', SALES_ORDER_CREATE: 'order:create', INVENTORY_TRANSFER_CREATE: 'stock_transfer:create' };
export function ProposalCard({ value, initialExecution, onChanged }) {
    const [detail, setDetail] = useState(false);
    const [busy, setBusy] = useState(false);
    const [confirmOpen, setConfirmOpen] = useState(false);
    const [execution, setExecution] = useState(null);
    const [executionOpen, setExecutionOpen] = useState(false);
    const [renderedAt] = useState(() => Date.now());
    const tenantId = useCopilotStore((state) => state.tenantId);
    const identity = useQuery({ queryKey: ['tenant', tenantId, 'copilot-current-identity'], queryFn: ({ signal }) => getCurrentIdentity(signal), enabled: tenantId != null });
    const allowed = identity.data?.permissions.includes(PERMISSIONS[value.action_type]) ?? false;
    const immutable = value.status === 'CANCELLED' || value.status === 'EXPIRED' || !allowed;
    const previewFresh = value.status === 'READY' && value.validation?.status === 'VALID' && new Date(value.validation.expires_at).getTime() > renderedAt;
    const visibleExecution = execution ?? initialExecution ?? null;
    const executionInProgress = visibleExecution !== null && !['FAILED', 'REJECTED', 'CANCELLED', 'EXPIRED'].includes(visibleExecution.status);
    const run = async (work, success) => {
        setBusy(true);
        try {
            const next = await work();
            onChanged(next);
            message.success(success);
        }
        catch (error) {
            message.error(error instanceof Error ? error.message : '操作失败');
        }
        finally {
            setBusy(false);
        }
    };
    const confirm = async () => { setBusy(true); try {
        const ticket = await createConfirmation(value);
        const result = await confirmExecution(ticket);
        setExecution(result);
        setConfirmOpen(false);
        message.success(result.status === 'WAITING_APPROVAL' ? '已提交审批' : '已提交受控执行');
    }
    catch (error) {
        message.error(error instanceof Error ? error.message : '确认失败');
    }
    finally {
        setBusy(false);
    } };
    return _jsxs("div", { className: "rounded-2xl border border-[color:var(--nv-primary)] bg-[var(--nv-bg-container)] p-4 shadow-[0_8px_24px_color-mix(in_srgb,var(--nv-primary)_8%,transparent)]", children: [_jsxs("div", { className: "flex flex-wrap items-center justify-between gap-2", children: [_jsxs("div", { children: [_jsx("div", { className: "font-semibold text-[color:var(--nv-text-primary)]", children: LABELS[value.action_type] }), _jsxs("div", { className: "text-xs text-[color:var(--nv-text-disabled)]", children: ["\u8349\u7A3F #", value.id, " \u00B7 \u7248\u672C ", value.current_revision] })] }), _jsx(Tag, { color: COLORS[value.status], children: value.status })] }), _jsx("div", { className: "mt-3", children: _jsx(ValidationResult, { value: value.validation }) }), _jsxs("div", { className: "mt-3 flex flex-wrap gap-2", children: [_jsx(Button, { icon: _jsx(FilePenLine, { size: 14 }), onClick: () => setDetail(true), disabled: immutable, children: "\u7F16\u8F91" }), _jsx(Button, { icon: _jsx(ShieldCheck, { size: 14 }), loading: busy, onClick: () => void run(() => validateProposal(value), '预检已更新'), disabled: immutable || value.status === 'NEEDS_INPUT', children: "\u91CD\u65B0\u9884\u68C0" }), _jsx(Button, { icon: _jsx(History, { size: 14 }), onClick: () => setDetail(true), children: "\u8BE6\u60C5\u4E0E\u5386\u53F2" }), _jsx(Button, { type: "primary", danger: true, icon: _jsx(Play, { size: 14 }), disabled: immutable || !previewFresh || executionInProgress, onClick: () => setConfirmOpen(true), children: "\u786E\u8BA4\u6267\u884C" }), visibleExecution && _jsx(Button, { onClick: () => setExecutionOpen(true), children: _jsx(ExecutionStatus, { value: visibleExecution.status }) }), _jsx(Button, { danger: true, icon: _jsx(Ban, { size: 14 }), disabled: immutable, onClick: () => Modal.confirm({ title: '取消这个业务草稿？', content: '取消后不能继续编辑或预检。', onOk: () => run(() => cancelProposal(value), '草稿已取消') }), children: "\u53D6\u6D88" })] }), _jsx("div", { className: "mt-3 text-xs text-[color:var(--nv-text-secondary)]", children: !allowed ? '当前权限不允许操作此草稿。' : 'V6 只有显式确认、必要审批和执行前复核全部通过后，才会在 ERP 创建草稿单据。' }), _jsx(ProposalDetail, { open: detail, proposal: value, busy: busy, onClose: () => setDetail(false), onSave: async (payload) => { await run(() => updateProposal(value, payload), '草稿已保存'); setDetail(false); } }), _jsx(ConfirmationDialog, { open: confirmOpen, proposal: value, busy: busy, onCancel: () => setConfirmOpen(false), onConfirm: () => void confirm() }), visibleExecution && _jsx(ExecutionDetail, { id: visibleExecution.id, open: executionOpen, onClose: () => setExecutionOpen(false) })] });
}
