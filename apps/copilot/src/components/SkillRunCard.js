import { jsx as _jsx, jsxs as _jsxs } from "react/jsx-runtime";
import { BookOpen, CheckCircle2, LoaderCircle, XCircle } from 'lucide-react';
export function SkillRunCard({ runs }) {
    if (!runs.length)
        return null;
    return (_jsx("div", { className: "mb-3 space-y-2", children: runs.map((run) => {
            const Icon = run.status === 'SUCCEEDED' ? CheckCircle2 : run.status === 'FAILED' ? XCircle : LoaderCircle;
            return (_jsxs("div", { className: "rounded-xl border border-indigo-100 bg-indigo-50/60 px-3 py-2 text-xs text-slate-600", children: [_jsxs("div", { className: "flex items-center gap-2 font-medium text-indigo-700", children: [_jsx(Icon, { size: 14, className: run.status === 'RUNNING' ? 'animate-spin' : '' }), _jsx("span", { children: run.skill_name }), _jsxs("span", { className: "font-normal text-slate-400", children: ["v", run.skill_version] }), _jsx("span", { className: "ml-auto", children: run.status })] }), _jsxs("div", { className: "mt-1 flex flex-wrap items-center gap-2 text-[11px] text-slate-500", children: [_jsxs("span", { children: ["SkillRun #", run.id] }), run.plan_id ? _jsxs("span", { children: ["Plan #", run.plan_id, " \u00B7 ", run.plan_step_key] }) : null, run.selection_method ? _jsx("span", { children: run.selection_method }) : null, run.loaded_resources.map((item) => (_jsxs("span", { className: "inline-flex items-center gap-1", children: [_jsx(BookOpen, { size: 11 }), item] }, item)))] }), run.selection_reason ? _jsx("div", { className: "mt-1 text-slate-500", children: run.selection_reason }) : null, run.missing_fields?.length ? _jsxs("div", { className: "mt-1 text-amber-700", children: ["\u5F85\u8865\u53C2\u6570\uFF1A", run.missing_fields.join('、')] }) : null, run.safe_error ? _jsx("div", { className: "mt-1 text-rose-600", children: run.safe_error }) : null] }, `${run.id}-${run.skill_key}`));
        }) }));
}
