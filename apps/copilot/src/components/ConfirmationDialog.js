import { jsx as _jsx, jsxs as _jsxs } from "react/jsx-runtime";
import { Alert, Descriptions, Modal } from 'antd';
import { useState } from 'react';
export function ConfirmationDialog({ open, proposal, busy, onCancel, onConfirm }) {
    const [renderedAt] = useState(() => Date.now());
    const previewOk = proposal.status === 'READY' && proposal.validation?.status === 'VALID' && new Date(proposal.validation.expires_at).getTime() > renderedAt;
    return _jsxs(Modal, { open: open, title: "\u786E\u8BA4\u521B\u5EFA\u771F\u5B9E ERP \u4E1A\u52A1\u8349\u7A3F", okText: "\u6211\u5DF2\u6838\u5BF9\uFF0C\u786E\u8BA4\u6267\u884C", cancelText: "\u8FD4\u56DE\u68C0\u67E5", confirmLoading: busy, okButtonProps: { danger: true, disabled: !previewOk }, onCancel: onCancel, onOk: onConfirm, destroyOnHidden: true, children: [_jsx(Alert, { className: "mb-4", type: "warning", showIcon: true, title: "\u8FD9\u662F\u4EBA\u5DE5\u6388\u6743\uFF0C\u4E0D\u4F1A\u81EA\u52A8\u63D0\u4EA4\u5BA1\u6838\u3001\u9884\u5360\u5E93\u5B58\u6216\u51FA\u5165\u5E93\u3002" }), _jsx(Descriptions, { size: "small", column: 1, bordered: true, items: [
                    { key: 'action', label: '动作', children: proposal.action_type },
                    { key: 'revision', label: '草稿版本', children: proposal.current_revision },
                    { key: 'risk', label: '风险', children: proposal.action_type === 'INVENTORY_TRANSFER_CREATE' ? '高风险，需异人审批' : '中风险，确认后执行' },
                    { key: 'effect', label: '业务影响', children: '在 ERP 创建一张草稿单据' },
                    { key: 'payload', label: '关键参数', children: _jsx("pre", { className: "m-0 whitespace-pre-wrap text-xs", children: JSON.stringify(proposal.payload, null, 2) }) },
                ] }), !previewOk && _jsx(Alert, { className: "mt-3", type: "error", title: "\u9884\u68C0\u65E0\u6548\u6216\u5DF2\u8FC7\u671F\uFF0C\u8BF7\u5148\u91CD\u65B0\u9884\u68C0\u3002" })] });
}
