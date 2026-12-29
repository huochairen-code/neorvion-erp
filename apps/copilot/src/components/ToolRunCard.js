import { jsx as _jsx, jsxs as _jsxs } from "react/jsx-runtime";
import { Check, ChevronDown, LoaderCircle, Wrench, X } from 'lucide-react';
import { useState } from 'react';
const LABELS = {
    get_sales_order: '查询销售订单',
    list_sales_orders: '查询销售订单',
    get_inventory: '查询库存',
    get_product: '查询商品',
    search_products: '搜索商品',
    list_purchase_orders: '查询采购订单',
    get_warehouse: '查询仓库',
    get_after_sale: '查询售后',
    search_knowledge: '检索知识库',
    list_knowledge_bases: '确认知识库范围',
    analyze_inventory_coverage: '分析库存覆盖天数',
};
function StatusIcon({ status }) {
    if (status === 'SUCCEEDED')
        return _jsx(Check, { size: 14, className: "text-emerald-600" });
    if (status === 'FAILED')
        return _jsx(X, { size: 14, className: "text-rose-500" });
    return _jsx(LoaderCircle, { size: 14, className: "animate-spin text-[color:var(--nv-primary)]" });
}
export function ToolRunCard({ runs }) {
    const [open, setOpen] = useState(true);
    if (!runs.length)
        return null;
    const running = runs.some((item) => item.status === 'RUNNING');
    return (_jsxs("div", { className: "mb-3 overflow-hidden rounded-xl border border-[color:var(--nv-border)] bg-[var(--nv-bg-layout)]", children: [_jsxs("button", { type: "button", onClick: () => setOpen((value) => !value), className: "flex w-full items-center justify-between px-3 py-2 text-left text-xs font-medium text-[color:var(--nv-text-secondary)] transition hover:bg-white/70", children: [_jsxs("span", { className: "flex items-center gap-2", children: [_jsx(Wrench, { size: 14, className: "text-[color:var(--nv-primary)]" }), running ? '正在收集业务证据' : `已完成 ${runs.length} 项工具调用`] }), _jsx(ChevronDown, { size: 14, className: `transition ${open ? 'rotate-180' : ''}` })] }), open ? (_jsx("div", { className: "space-y-2 border-t border-[color:var(--nv-border)] px-3 py-2", children: runs.map((run) => (_jsxs("div", { className: "rounded-lg bg-white px-3 py-2", children: [_jsxs("div", { className: "flex items-center gap-2 text-sm text-[color:var(--nv-text-primary)]", children: [_jsx(StatusIcon, { status: run.status }), _jsx("span", { className: "font-medium", children: LABELS[run.tool_name] ?? run.tool_name }), run.duration_ms != null ? (_jsxs("span", { className: "text-xs text-[color:var(--nv-text-disabled)]", children: [run.duration_ms, "ms"] })) : null] }), run.output_summary ? (_jsx("p", { className: "mt-1 text-xs leading-5 text-[color:var(--nv-text-secondary)]", children: run.output_summary })) : run.input_summary ? (_jsx("p", { className: "mt-1 truncate text-xs text-[color:var(--nv-text-disabled)]", children: run.input_summary })) : null] }, run.tool_call_id))) })) : null] }));
}
