import { jsx as _jsx, jsxs as _jsxs } from "react/jsx-runtime";
import { ImagePlay, PenLine } from 'lucide-react';
import { BrandMark } from '@/components/BrandMark';
const COPY = {
    ads: {
        icon: ImagePlay,
        title: 'AI 广告创作',
        subtitle: '广告图片生成与广告文案生成即将在此聚合上线。',
        items: ['根据商品与卖点生成广告图', '产出可用于投放的广告文案', '生成结果将写入同一套素材库'],
    },
};
export function ComingSoon({ kind }) {
    const item = COPY[kind];
    const Icon = item.icon;
    return (_jsx("div", { className: "nv-page-body", style: { display: 'grid', placeItems: 'center' }, children: _jsxs("section", { className: "nv-page", style: { width: '100%', maxWidth: 560 }, children: [_jsx("header", { className: "nv-page-header", style: { justifyContent: 'center', textAlign: 'center' }, children: _jsxs("div", { children: [_jsx("div", { style: {
                                    display: 'grid',
                                    placeItems: 'center',
                                    width: 48,
                                    height: 48,
                                    margin: '0 auto 12px',
                                    borderRadius: 'var(--nv-radius-card)',
                                    background: 'var(--nv-bg-selected)',
                                    color: 'var(--nv-primary)',
                                }, children: _jsx(Icon, { size: 22 }) }), _jsxs("div", { style: { display: 'flex', alignItems: 'center', justifyContent: 'center', gap: 8 }, children: [_jsx(BrandMark, { size: 28 }), _jsx("h1", { children: item.title })] }), _jsx("p", { children: item.subtitle })] }) }), _jsx("div", { className: "nv-stack", children: item.items.map((line) => (_jsxs("div", { style: {
                            display: 'flex',
                            alignItems: 'center',
                            gap: 12,
                            padding: '12px 16px',
                            border: '1px solid var(--nv-border)',
                            borderRadius: 'var(--nv-radius-card)',
                            background: 'var(--nv-bg-container)',
                            color: 'var(--nv-text-primary)',
                            fontSize: 13,
                        }, children: [_jsx(PenLine, { size: 16, className: "shrink-0", style: { color: 'var(--nv-primary)' } }), line] }, line))) }), _jsx("p", { style: { textAlign: 'center', color: 'var(--nv-text-secondary)', fontSize: 12, margin: 0 }, children: "\u529F\u80FD\u6B63\u5728\u5EFA\u8BBE\u4E2D" })] }) }));
}
