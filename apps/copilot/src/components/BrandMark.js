import { jsx as _jsx } from "react/jsx-runtime";
import { Sparkles } from 'lucide-react';
export function BrandMark({ size = 36 }) {
    const icon = Math.max(14, Math.round(size * 0.52));
    return (_jsx("span", { "aria-hidden": true, className: "inline-flex shrink-0 items-center justify-center", style: {
            width: size,
            height: size,
            borderRadius: 'var(--nv-radius-card)',
            color: 'var(--nv-primary-text)',
            background: 'var(--nv-primary)',
        }, children: _jsx(Sparkles, { size: icon, strokeWidth: 2.2, fill: "none" }) }));
}
