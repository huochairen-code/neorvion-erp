import { jsx as _jsx, jsxs as _jsxs } from "react/jsx-runtime";
import { Button, Form, Input, InputNumber, Space } from 'antd';
import { RemoteErpSelect } from './RemoteErpSelect';
const ID_LABELS = {
    supplier_id: '供应商 ID', customer_id: '客户 ID', warehouse_id: '仓库 ID',
    source_warehouse_id: '调出仓库 ID', target_warehouse_id: '调入仓库 ID',
};
const ID_KINDS = {
    supplier_id: 'supplier', customer_id: 'customer', warehouse_id: 'warehouse',
    source_warehouse_id: 'warehouse', target_warehouse_id: 'warehouse',
};
export function ProposalEditor({ proposal, disabled, onSave }) {
    const [form] = Form.useForm();
    const initial = { ...proposal.payload };
    const topFields = proposal.editable_fields.filter((field) => field !== 'items' && field !== 'remark' && field !== 'expected_arrival_date');
    return (_jsxs(Form, { form: form, layout: "vertical", initialValues: initial, onFinish: async (values) => {
            await onSave(values);
        }, children: [_jsxs("div", { className: "grid grid-cols-1 gap-x-3 md:grid-cols-2", children: [topFields.map((field) => ID_LABELS[field] ? (_jsx(Form.Item, { name: field, label: ID_LABELS[field], children: _jsx(RemoteErpSelect, { kind: ID_KINDS[field], placeholder: `请选择${ID_LABELS[field]}` }) }, field)) : (_jsx(Form.Item, { name: field, label: field, children: _jsx(Input, { maxLength: 255 }) }, field))), proposal.editable_fields.includes('expected_arrival_date') ? _jsx(Form.Item, { name: "expected_arrival_date", label: "\u9884\u8BA1\u5230\u8D27\u65E5\u671F", children: _jsx(Input, { type: "date" }) }) : null] }), _jsx(Form.List, { name: "items", children: (fields, { add, remove }) => _jsxs("div", { className: "space-y-2", children: [_jsx("div", { className: "text-sm font-medium text-[#334155]", children: "\u660E\u7EC6" }), fields.map(({ key, name }) => _jsxs(Space, { align: "baseline", wrap: true, children: [_jsx(Form.Item, { name: [name, 'sku_id'], rules: [{ required: true, message: '请选择 SKU' }], children: _jsx(RemoteErpSelect, { kind: "sku", placeholder: "\u641C\u7D22 SKU" }) }), _jsx(Form.Item, { name: [name, 'quantity'], rules: [{ required: true, message: '请填写数量' }], children: _jsx(InputNumber, { min: 1, placeholder: "\u6570\u91CF" }) }), proposal.action_type !== 'INVENTORY_TRANSFER_CREATE' ? _jsx(Form.Item, { name: [name, 'unit_price'], children: _jsx(InputNumber, { min: 0, precision: 2, placeholder: "\u5355\u4EF7\uFF08\u53EF\u9009\uFF09" }) }) : null, _jsx(Button, { danger: true, type: "text", onClick: () => remove(name), children: "\u5220\u9664" })] }, key)), _jsx(Button, { type: "dashed", onClick: () => add({}), children: "\u6DFB\u52A0\u660E\u7EC6" })] }) }), _jsx(Form.Item, { name: "remark", label: "\u5907\u6CE8", className: "mt-3", children: _jsx(Input.TextArea, { maxLength: 255 }) }), _jsx(Button, { htmlType: "submit", type: "primary", disabled: disabled, children: "\u4FDD\u5B58\u4FEE\u6539" })] }));
}
