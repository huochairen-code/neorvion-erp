import { jsxs as _jsxs, jsx as _jsx } from "react/jsx-runtime";
import { Card } from 'antd';
import { WorkflowStatus } from './WorkflowStatus';
export function WorkflowStepCard({ value }) {
    return (_jsxs(Card, { size: "small", title: _jsxs("span", { children: [value.step_key, " ", _jsx(WorkflowStatus, { value: value.status })] }), children: [_jsxs("div", { style: { fontSize: 12, color: 'var(--nv-text-secondary)' }, children: [value.step_type, " \u00B7 \u5C1D\u8BD5 ", value.attempt_count] }), value.error_code ? (_jsxs("div", { style: { marginTop: 8, fontSize: 13, color: 'var(--nv-error)' }, children: ["\u9519\u8BEF\uFF1A", value.error_code] })) : null] }));
}
