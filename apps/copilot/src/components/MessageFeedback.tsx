import { useState } from 'react';
import { upsertMessageFeedback } from '@/api/conversations';
import type { Message, MessageFeedback as Feedback } from '@/types';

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
] as const;

export function MessageFeedback({
  conversationId,
  message,
}: {
  conversationId: number | null;
  message: Message;
}) {
  const [open, setOpen] = useState(false);
  const [reason, setReason] = useState(message.feedback?.reason || 'INTENT_ERROR');
  const [comment, setComment] = useState(message.feedback?.comment || '');
  const [expected, setExpected] = useState(message.feedback?.expected_answer || '');
  const [current, setCurrent] = useState<Feedback | null>(message.feedback ?? null);
  const [error, setError] = useState('');
  const [saving, setSaving] = useState(false);
  if (message.role !== 'assistant' || message.id <= 0 || message.status === 'RUNNING') return null;
  if (conversationId == null) return null;

  const submit = async (rating: 'UP' | 'DOWN') => {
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
    } catch (err) {
      setError(err instanceof Error ? err.message : '反馈提交失败，对话不受影响');
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="mt-2 text-xs text-[color:var(--nv-text-secondary)]">
      <div className="flex items-center gap-2">
        <button
          type="button"
          disabled={saving}
          onClick={() => void submit('UP')}
          className={`rounded px-2 py-1 ${current?.rating === 'UP' ? 'bg-[var(--nv-bg-selected)] text-[color:var(--nv-primary)]' : 'hover:underline'}`}
        >
          有帮助
        </button>
        <button
          type="button"
          disabled={saving}
          onClick={() => setOpen((value) => !value)}
          className={`rounded px-2 py-1 ${current?.rating === 'DOWN' ? 'text-rose-500' : 'hover:underline'}`}
        >
          没帮助
        </button>
        {current ? <span>已反馈{current.rating === 'UP' ? '点赞' : '点踩'}</span> : null}
      </div>
      {open ? (
        <div className="mt-2 max-w-md space-y-2 rounded-lg border border-[color:var(--nv-border)] p-3">
          <select
            className="w-full rounded border border-[color:var(--nv-border)] bg-transparent px-2 py-1"
            value={reason}
            onChange={(event) => setReason(event.target.value)}
          >
            {FEEDBACK_REASONS.map((item) => (
              <option key={item.value} value={item.value}>
                {item.label}
              </option>
            ))}
          </select>
          <textarea
            className="w-full rounded border border-[color:var(--nv-border)] bg-transparent px-2 py-1"
            rows={2}
            placeholder="补充意见（可选）"
            value={comment}
            onChange={(event) => setComment(event.target.value)}
          />
          <textarea
            className="w-full rounded border border-[color:var(--nv-border)] bg-transparent px-2 py-1"
            rows={2}
            placeholder="你认为正确的回答（可选）"
            value={expected}
            onChange={(event) => setExpected(event.target.value)}
          />
          <button
            type="button"
            disabled={saving}
            onClick={() => void submit('DOWN')}
            className="text-[color:var(--nv-primary)] hover:underline"
          >
            提交点踩
          </button>
        </div>
      ) : null}
      {error ? <div className="mt-1 text-rose-500">{error}</div> : null}
    </div>
  );
}
