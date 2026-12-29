import { jsx as _jsx } from "react/jsx-runtime";
import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it } from 'vitest';
import { ContextDebugCard } from './ContextDebugCard';
describe('ContextDebugCard', () => {
    it('does not render without debug payload', () => {
        expect(renderToStaticMarkup(_jsx(ContextDebugCard, { debug: null }))).toBe('');
    });
    it('shows task, rewrite and token budget without raw prompts', () => {
        const html = renderToStaticMarkup(_jsx(ContextDebugCard, { debug: {
                business_task_id: 9,
                task_relation: 'CONTINUE_TASK',
                task_type: 'sales_order.query',
                history_message_count: 4,
                sources: ['message', 'entity'],
                summary_used: true,
                summary_version: 2,
                query_rewrite: { triggered: true, reason: 'rule_anaphora', used_query: '采购金额超过5万元如何审批' },
                token: { window: 8192, used: 1200, method: 'estimate' },
                trim_reasons: [{ step: 'trim_old_turns' }],
                memory_count: 1,
                used_memory_ids: [3],
            } }));
        expect(html).toContain('当前任务 9');
        expect(html).toContain('本轮历史消息 4 条');
        expect(html).toContain('摘要 v2');
        expect(html).toContain('采购金额超过5万元如何审批');
        expect(html).toContain('Token 预算 8192');
        expect(html).toContain('长期记忆 1 条');
        expect(html).not.toContain('system prompt');
    });
});
