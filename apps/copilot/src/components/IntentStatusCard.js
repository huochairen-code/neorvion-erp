import { jsx as _jsx, jsxs as _jsxs } from "react/jsx-runtime";
import { HelpCircle, ListChecks, PauseCircle } from 'lucide-react';
export function IntentStatusCard({ status, onCancel, onSelectTask, onStartNew, }) {
    if (!status?.status_text && !status?.candidates?.length)
        return null;
    const pending = Boolean(status?.pending) ||
        status?.decision === 'INSUFFICIENT' ||
        status?.decision === 'AMBIGUOUS' ||
        status?.relation === 'AMBIGUOUS';
    const Icon = pending ? HelpCircle : status?.pending ? PauseCircle : ListChecks;
    return (_jsxs("div", { className: "mb-3 rounded-xl border border-slate-200 bg-slate-50 px-3 py-2 text-xs text-slate-600", children: [_jsxs("div", { className: "flex items-center gap-2 font-medium text-slate-700", children: [_jsx(Icon, { size: 14 }), _jsx("span", { children: status?.status_text || status?.clarification || '当前任务' }), status?.decision || status?.relation ? (_jsx("span", { className: "ml-auto font-normal text-slate-400", children: status.relation || status.decision })) : null] }), status?.missing_slots?.length ? (_jsxs("div", { className: "mt-1 text-amber-700", children: ["\u5F85\u8865\uFF1A", status.missing_slots.join('、')] })) : null, status?.candidates?.length ? (_jsxs("div", { className: "mt-2 flex flex-wrap gap-1.5", children: [status.candidates.map((task) => (_jsxs("button", { type: "button", className: "rounded-lg border border-indigo-200 bg-white px-2 py-1 text-[11px] text-indigo-700 hover:bg-indigo-50", onClick: () => onSelectTask?.(task), children: ["\u7EE7\u7EED\uFF1A", task.goal.slice(0, 24) || `任务 ${task.id}`] }, task.id))), onStartNew ? (_jsx("button", { type: "button", className: "rounded-lg px-2 py-1 text-[11px] text-slate-500 hover:underline", onClick: onStartNew, children: "\u5F00\u59CB\u65B0\u4EFB\u52A1" })) : null] })) : null, pending && onCancel ? (_jsx("button", { type: "button", className: "mt-2 text-[11px] text-indigo-600 hover:underline", onClick: onCancel, children: "\u53D6\u6D88\u672C\u6B21\u8865\u5145" })) : null] }));
}
