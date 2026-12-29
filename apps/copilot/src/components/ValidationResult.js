import { jsx as _jsx, jsxs as _jsxs } from "react/jsx-runtime";
import { Alert } from 'antd';
export function ValidationResult({ value }) {
    if (!value)
        return _jsx(Alert, { type: "info", showIcon: true, message: "\u5C1A\u672A\u9884\u68C0", description: "\u4FDD\u5B58\u5B8C\u6574\u5B57\u6BB5\u540E\u53EF\u6267\u884C ERP \u65E0\u526F\u4F5C\u7528\u9884\u68C0\u3002" });
    const problems = [...value.errors, ...value.warnings];
    return (_jsxs("div", { className: "space-y-2", children: [_jsx(Alert, { showIcon: true, type: value.status === 'VALID' ? 'success' : value.status === 'UNAVAILABLE' ? 'warning' : 'error', message: value.status === 'VALID' ? '草稿预检通过' : value.status === 'UNAVAILABLE' ? 'ERP 预检暂时不可用' : '草稿预检未通过', description: value.status === 'VALID' ? '结果仅代表预检时点，未创建任何 ERP 单据。' : undefined }), value.missing_fields.length ? _jsxs("div", { className: "text-sm text-amber-700", children: ["\u5F85\u8865\u5145\uFF1A", value.missing_fields.join('、')] }) : null, problems.map((item, index) => (_jsxs("div", { className: "rounded-lg bg-[#F8FAFC] px-3 py-2 text-sm text-[#475569]", children: [item.message, item.field ? `（${item.field}）` : ''] }, `${item.code}-${index}`)))] }));
}
