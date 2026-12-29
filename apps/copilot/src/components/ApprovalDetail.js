import { jsxs as _jsxs, jsx as _jsx, Fragment as _Fragment } from "react/jsx-runtime";
import { Button, Input, Modal, message } from 'antd';
import { useState } from 'react';
import { decideApproval } from '@/api/executions';
export function ApprovalDetail({ value, open, onClose, onChanged }) {
    const [reason, setReason] = useState('');
    const [busy, setBusy] = useState(false);
    const decide = async (approve) => { setBusy(true); try {
        await decideApproval(value.id, approve, reason);
        message.success(approve ? '已批准，等待申请人执行' : '已拒绝');
        onChanged();
        onClose();
    }
    catch (e) {
        message.error(e instanceof Error ? e.message : '审批失败');
    }
    finally {
        setBusy(false);
    } };
    return _jsxs(Modal, { open: open, title: `审批 #${value.id}`, onCancel: onClose, okText: "\u6279\u51C6", cancelText: "\u5173\u95ED", confirmLoading: busy, onOk: () => void decide(true), footer: (_, { OkBtn, CancelBtn }) => _jsxs(_Fragment, { children: [_jsx(CancelBtn, {}), _jsx(Button, { danger: true, loading: busy, onClick: () => void decide(false), children: "\u62D2\u7EDD" }), _jsx(OkBtn, {})] }), children: [_jsxs("div", { className: "mb-3 text-sm", children: ["\u7533\u8BF7\u4EBA\uFF1A", value.applicant_user_id, " \u00B7 Proposal #", value.proposal_id, " \u00B7 revision ", value.proposal_revision] }), _jsx(Input.TextArea, { value: reason, onChange: e => setReason(e.target.value), maxLength: 500, placeholder: "\u5BA1\u6279\u610F\u89C1\uFF08\u62D2\u7EDD\u65F6\u5EFA\u8BAE\u586B\u5199\uFF09", rows: 4 })] });
}
