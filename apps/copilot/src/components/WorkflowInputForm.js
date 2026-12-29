import { jsx as _jsx, Fragment as _Fragment, jsxs as _jsxs } from "react/jsx-runtime";
import { Button, Form, Input, InputNumber, Modal, Select } from 'antd';
import { useState } from 'react';
export function WorkflowInputForm({ open, onClose, onSubmit }) {
    const [form] = Form.useForm();
    const [busy, setBusy] = useState(false);
    const type = Form.useWatch('workflow_type', form);
    return _jsx(Modal, { open: open, title: "\u521B\u5EFA\u4E1A\u52A1\u5DE5\u4F5C\u6D41", footer: null, onCancel: onClose, destroyOnHidden: true, children: _jsxs(Form, { form: form, layout: "vertical", initialValues: { workflow_type: 'INVENTORY_REPLENISHMENT_WORKFLOW', days: 30 }, onFinish: async (v) => { setBusy(true); try {
                const input = v.workflow_type === 'INVENTORY_REPLENISHMENT_WORKFLOW' ? { sku_code: v.sku_code, days: v.days, warehouse_id: v.warehouse_id, knowledge_base_ids: v.knowledge_base_id ? [v.knowledge_base_id] : [] } : { order_id: v.order_id, knowledge_base_ids: v.knowledge_base_id ? [v.knowledge_base_id] : [] };
                await onSubmit(v.workflow_type, input, v.conversation_id);
                form.resetFields();
                onClose();
            }
            finally {
                setBusy(false);
            } }, children: [_jsx(Form.Item, { name: "workflow_type", label: "\u5DE5\u4F5C\u6D41", rules: [{ required: true }], children: _jsx(Select, { options: [{ value: 'INVENTORY_REPLENISHMENT_WORKFLOW', label: '智能采购分析' }, { value: 'SALES_ORDER_REVIEW_WORKFLOW', label: '销售订单只读审查' }] }) }), type === 'SALES_ORDER_REVIEW_WORKFLOW' ? _jsx(Form.Item, { name: "order_id", label: "\u9500\u552E\u8BA2\u5355 ID", rules: [{ required: true }], children: _jsx(InputNumber, { min: 1, className: "w-full" }) }) : _jsxs(_Fragment, { children: [_jsx(Form.Item, { name: "sku_code", label: "SKU \u7F16\u7801", rules: [{ required: true }], children: _jsx(Input, {}) }), _jsx(Form.Item, { name: "days", label: "\u9500\u91CF\u533A\u95F4\uFF08\u5929\uFF09", children: _jsx(InputNumber, { min: 1, max: 365, className: "w-full" }) }), _jsx(Form.Item, { name: "warehouse_id", label: "\u5206\u6790\u4ED3\u5E93 ID\uFF08\u53EF\u9009\uFF09", children: _jsx(InputNumber, { min: 1, className: "w-full" }) }), _jsx(Form.Item, { name: "conversation_id", label: "\u5173\u8054\u4F1A\u8BDD ID\uFF08\u751F\u6210\u91C7\u8D2D\u8349\u7A3F\u65F6\u5FC5\u9700\uFF09", children: _jsx(InputNumber, { min: 1, className: "w-full" }) })] }), _jsx(Form.Item, { name: "knowledge_base_id", label: "Knowledge Base ID\uFF08\u53EF\u9009\uFF09", children: _jsx(InputNumber, { min: 1, className: "w-full" }) }), _jsx(Button, { htmlType: "submit", type: "primary", loading: busy, children: "\u521B\u5EFA\u5E76\u5206\u6790" })] }) });
}
