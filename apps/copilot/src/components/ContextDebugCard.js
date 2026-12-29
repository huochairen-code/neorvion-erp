import { jsxs as _jsxs, jsx as _jsx } from "react/jsx-runtime";
import { Collapse } from 'antd';
function trimLabel(reasons) {
    if (!reasons?.length)
        return '未裁剪';
    return reasons
        .map((item) => String(item.step ?? item.detail ?? 'trim'))
        .join('、');
}
export function ContextDebugCard({ debug }) {
    if (!debug)
        return null;
    const rewrite = debug.query_rewrite;
    const token = debug.token;
    return (_jsx(Collapse, { className: "mb-3!", size: "small", defaultActiveKey: ['context'], items: [
            {
                key: 'context',
                label: '上下文调试',
                children: (_jsxs("div", { className: "space-y-1 text-xs text-slate-600", children: [_jsxs("div", { children: ["\u5F53\u524D\u4EFB\u52A1 ", debug.business_task_id ?? '无', " \u00B7 ", debug.task_relation ?? '-', " \u00B7 ", debug.task_type ?? '-'] }), _jsxs("div", { children: ["\u672C\u8F6E\u5386\u53F2\u6D88\u606F ", debug.history_message_count ?? 0, " \u6761"] }), _jsxs("div", { children: ["\u6765\u6E90 ", (debug.sources ?? []).join('、') || '本轮用户消息'] }), _jsxs("div", { children: ["\u6458\u8981 ", debug.summary_used ? `v${debug.summary_version ?? '-'}` : '未使用'] }), _jsxs("div", { children: ["Query Rewrite", ' ', rewrite?.triggered ? `${rewrite.reason} → ${rewrite.used_query ?? ''}` : '未触发'] }), _jsxs("div", { children: ["Token \u9884\u7B97 ", token?.window ?? '-', " \u00B7 \u5DF2\u7528 ", token?.used ?? '-', " \u00B7 \u65B9\u6CD5 ", token?.method ?? 'estimate'] }), _jsxs("div", { children: ["\u88C1\u526A ", trimLabel(debug.trim_reasons)] }), _jsxs("div", { children: ["\u957F\u671F\u8BB0\u5FC6 ", debug.memory_count ?? 0, " \u6761", (debug.used_memory_ids ?? []).length
                                    ? ` · id ${(debug.used_memory_ids ?? []).join(',')}`
                                    : ''] })] })),
            },
        ] }));
}
