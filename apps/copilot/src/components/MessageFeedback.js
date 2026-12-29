import { jsx as _jsx, jsxs as _jsxs } from "react/jsx-runtime";
import { useState } from 'react';
import { upsertMessageFeedback } from '@/api/conversations';
export const FEEDBACK_REASONS = [
    { value: 'INTENT_ERROR', label: '意图理解错误' },
    { value: 'ANSWER_ERROR', label: '回答内容错误' },
    { value: 'TOOL_SELECTION_ERROR', label: '工具选择错误' },
    { value: 'TOOL_EXECUTION_ERROR', label: '工具执行错误' },
    { value: 'RETRIEVAL_INACCURATE', label: '检索结果不准确' },
    { value: 'INCOMPLETE', label: '回答不完整' },
    { value: 'HALLUCINATION', label: '幻觉或缺乏依据' },
    { value: 'TOO_SLOW', label: '响应速度过慢' },
    { value: 'OTHER', label: '其他问题' },
];
export function MessageFeedback({ conversationId, message, }) {
    const [open, setOpen] = useState(false);
    const [reason, setReason] = useState(message.feedback?.reason || 'INTENT_ERROR');
    const [comment, setComment] = useState(message.feedback?.comment || '');
    const [expected, setExpected] = useState(message.feedback?.expected_answer || '');
    const [current, setCurrent] = useState(message.feedback ?? null);
    const [error, setError] = useState('');
    const [saving, setSaving] = useState(false);
    if (message.role !== 'assistant' || message.id <= 0 || message.status === 'RUNNING')
        return null;
    if (conversationId == null)
        return null;
    const submit = async (rating) => {
        setError('');
        setSaving(true);
        try {
            const row = await upsertMessageFeedback(conversationId, message.id, {
                rating,
                reason: rating === 'DOWN' ? reason : undefined,
                comment: rating === 'DOWN' ? comment : '',
                expected_answer: rating === 'DOWN' ? expected : '',
            });
            setCurrent(row);
            setOpen(false);
        }
        catch (err) {
            setError(err instanceof Error ? err.message : '反馈提交失败，对话不受影响');
        }
        finally {
            setSaving(false);
        }
    };
    return (_jsxs("div", { className: "mt-2 text-xs text-[color:var(--nv-text-secondary)]", children: [_jsxs("div", { className: "flex items-center gap-2", children: [_jsx("button", { type: "button", disabled: saving, onClick: () => void submit('UP'), className: `rounded px-2 py-1 ${current?.rating === 'UP' ? 'bg-[var(--nv-bg-selected)] text-[color:var(--nv-primary)]' : 'hover:underline'}`, children: "\u6709\u5E2E\u52A9" }), _jsx("button", { type: "button", disabled: saving, onClick: () => setOpen((value) => !value), className: `rounded px-2 py-1 ${current?.rating === 'DOWN' ? 'text-rose-500' : 'hover:underline'}`, children: "\u6CA1\u5E2E\u52A9" }), current ? _jsxs("span", { children: ["\u5DF2\u53CD\u9988", current.rating === 'UP' ? '点赞' : '点踩'] }) : null] }), open ? (_jsxs("div", { className: "mt-2 max-w-md space-y-2 rounded-lg border border-[color:var(--nv-border)] p-3", children: [_jsx("select", { className: "w-full rounded border border-[color:var(--nv-border)] bg-transparent px-2 py-1", value: reason, onChange: (event) => setReason(event.target.value), children: FEEDBACK_REASONS.map((item) => (_jsx("option", { value: item.value, children: item.label }, item.value))) }), _jsx("textarea", { className: "w-full rounded border border-[color:var(--nv-border)] bg-transparent px-2 py-1", rows: 2, placeholder: "\u8865\u5145\u610F\u89C1\uFF08\u53EF\u9009\uFF09", value: comment, onChange: (event) => setComment(event.target.value) }), _jsx("textarea", { className: "w-full rounded border border-[color:var(--nv-border)] bg-transparent px-2 py-1", rows: 2, placeholder: "\u4F60\u8BA4\u4E3A\u6B63\u786E\u7684\u56DE\u7B54\uFF08\u53EF\u9009\uFF09", value: expected, onChange: (event) => setExpected(event.target.value) }), _jsx("button", { type: "button", disabled: saving, onClick: () => void submit('DOWN'), className: "text-[color:var(--nv-primary)] hover:underline", children: "\u63D0\u4EA4\u70B9\u8E29" })] })) : null, error ? _jsx("div", { className: "mt-1 text-rose-500", children: error }) : null] }));
}
