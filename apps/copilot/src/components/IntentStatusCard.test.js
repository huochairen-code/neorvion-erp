import { jsx as _jsx } from "react/jsx-runtime";
import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it, vi } from 'vitest';
import { IntentStatusCard } from './IntentStatusCard';
describe('IntentStatusCard', () => {
    it('shows a compact intent summary without raw JSON', () => {
        const html = renderToStaticMarkup(_jsx(IntentStatusCard, { status: { status_text: '已识别：库存查询', decision: 'CLEAR', intents: ['inventory.query'] } }));
        expect(html).toContain('已识别：库存查询');
        expect(html).not.toContain('inventory.query');
    });
    it('offers cancel only while pending', () => {
        const html = renderToStaticMarkup(_jsx(IntentStatusCard, { status: { status_text: '需要补充：供应商', decision: 'INSUFFICIENT', pending: true, missing_slots: ['supplier'] }, onCancel: () => undefined }));
        expect(html).toContain('取消本次补充');
        expect(html).toContain('待补：supplier');
    });
    it('renders candidate tasks for clarification', () => {
        const html = renderToStaticMarkup(_jsx(IntentStatusCard, { status: {
                status_text: '需要确认当前任务',
                relation: 'AMBIGUOUS',
                pending: true,
                candidates: [
                    { id: 1, status: 'ACTIVE', goal: '查订单 A', task_type: 'sales_order.query', version: 1 },
                    { id: 2, status: 'SUSPENDED', goal: '分析售后', task_type: 'after_sale.analysis', version: 2 },
                ],
            }, onSelectTask: vi.fn(), onStartNew: vi.fn() }));
        expect(html).toContain('继续：查订单 A');
        expect(html).toContain('开始新任务');
    });
});
