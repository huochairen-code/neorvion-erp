import { jsx as _jsx, jsxs as _jsxs } from "react/jsx-runtime";
import { Timeline } from 'antd';
export function WorkflowTimeline({ items }) {
    return (_jsx(Timeline, { items: items.map((x) => ({
            children: (_jsxs("div", { children: [_jsx("div", { style: { fontSize: 13, fontWeight: 600 }, children: x.event_type }), _jsx("div", { style: { fontSize: 12, color: 'var(--nv-text-secondary)' }, children: new Date(x.created_at).toLocaleString() })] })),
        })) }));
}
