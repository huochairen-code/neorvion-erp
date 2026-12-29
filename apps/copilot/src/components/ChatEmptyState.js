import { jsx as _jsx, jsxs as _jsxs } from "react/jsx-runtime";
import { ClipboardList, Headphones, Package, ShoppingCart } from 'lucide-react';
import { BrandMark } from '@/components/BrandMark';
const QUICK_PROMPTS = [
    { icon: ShoppingCart, text: '帮我分析近期销售订单' },
    { icon: Package, text: '查询库存不足的商品' },
    { icon: ClipboardList, text: '查看待处理采购订单' },
    { icon: Headphones, text: '分析近期售后情况' },
];
export function ChatEmptyState({ disabled, onPrompt, }) {
    return (_jsxs("div", { className: "copilot-fade mx-auto flex min-h-full w-full max-w-[var(--nv-chat-max-width)] flex-col items-center justify-center px-6 py-10", children: [_jsx(BrandMark, { size: 56 }), _jsx("h1", { className: "mt-6 text-center text-[28px] font-semibold tracking-tight text-[color:var(--nv-text-primary)]", children: "\u4ECA\u5929\u6709\u4EC0\u4E48\u53EF\u4EE5\u5E2E\u4F60\uFF1F" }), _jsx("p", { className: "mt-2 max-w-lg text-center text-sm leading-6 text-[color:var(--nv-text-secondary)]", children: "\u67E5\u8BE2\u8BA2\u5355\u3001\u5206\u6790\u5E93\u5B58\u3001\u4E86\u89E3\u4E1A\u52A1\uFF0C\u8BA9 AI \u5E2E\u4F60\u5904\u7406\u65E5\u5E38\u5DE5\u4F5C\u3002" }), _jsx("div", { className: "mt-8 grid w-full grid-cols-1 gap-3 sm:grid-cols-2", children: QUICK_PROMPTS.map((item) => (_jsxs("button", { type: "button", disabled: disabled, onClick: () => onPrompt(item.text), className: "group flex items-start gap-3 rounded-[var(--nv-radius-card)] border border-[color:var(--nv-border)] bg-[var(--nv-bg-container)] px-4 py-4 text-left  transition  hover:border-[color:var(--nv-primary)]  disabled:cursor-not-allowed disabled:opacity-50", children: [_jsx("span", { className: "copilot-prompt-icon mt-0.5 flex h-9 w-9 shrink-0 items-center justify-center rounded-[var(--nv-radius-control)]", children: _jsx(item.icon, { size: 18 }) }), _jsx("span", { className: "text-sm font-medium leading-6 text-[color:var(--nv-text-primary)]", children: item.text })] }, item.text))) })] }));
}
