import { jsx as _jsx, jsxs as _jsxs } from "react/jsx-runtime";
import { Button, InputNumber } from 'antd';
import { useState } from 'react';
export function WorkflowRecoveryPanel({ value, busy, onResume, onRetry, onCancel, }) {
    const [supplier, setSupplier] = useState(null);
    const [warehouse, setWarehouse] = useState(null);
    const [quantity, setQuantity] = useState(null);
    const [execution, setExecution] = useState(null);
    return (_jsxs("div", { className: "nv-stack", children: [value.status === 'WAITING_INPUT' ? (_jsxs("div", { className: "nv-toolbar", children: [_jsx(InputNumber, { placeholder: "\u4F9B\u5E94\u5546 ID", min: 1, value: supplier, onChange: setSupplier }), _jsx(InputNumber, { placeholder: "\u91C7\u8D2D\u4ED3\u5E93 ID", min: 1, value: warehouse, onChange: setWarehouse }), _jsx(InputNumber, { placeholder: "\u91C7\u8D2D\u6570\u91CF", min: 1, value: quantity, onChange: setQuantity }), _jsx(Button, { type: "primary", disabled: !supplier || !warehouse || !quantity, loading: busy, onClick: () => onResume({
                            supplier_id: supplier,
                            purchase_warehouse_id: warehouse,
                            purchase_quantity: quantity,
                        }), children: "\u8865\u5145\u5E76\u7EE7\u7EED" })] })) : null, ['WAITING_CONFIRMATION', 'WAITING_APPROVAL', 'RECONCILING'].includes(value.status) ? (_jsxs("div", { className: "nv-toolbar", children: [_jsx(InputNumber, { placeholder: "V6 Execution ID", min: 1, value: execution, onChange: setExecution }), _jsx(Button, { type: "primary", disabled: !execution, loading: busy, onClick: () => onResume({ execution_id: execution }), children: "\u5173\u8054\u6267\u884C\u5E76\u5237\u65B0" })] })) : null, _jsxs("div", { className: "nv-actions", children: [['PAUSED', 'FAILED'].includes(value.status) ? (_jsx(Button, { loading: busy, onClick: onRetry, children: "\u5B89\u5168\u91CD\u8BD5" })) : null, ['SUCCEEDED', 'CANCELLED', 'EXPIRED'].includes(value.status) ? null : (_jsx(Button, { danger: true, loading: busy, onClick: onCancel, children: "\u505C\u6B62\u540E\u7EED\u8C03\u5EA6" }))] })] }));
}
