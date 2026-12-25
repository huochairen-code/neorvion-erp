import { App, Button, Input, Select, Space } from 'antd';
import { useState } from 'react';
import type { KnowledgeMessage } from '@neorvion/shared';
import { upsertMessageFeedback } from '@/api/rag';

const REASONS = [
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

export function MessageFeedback({
  conversationId,
  message,
}: {
  conversationId: number;
  message: KnowledgeMessage;
}) {
  const { message: toast } = App.useApp();
  const [open, setOpen] = useState(false);
  const [reason, setReason] = useState(message.feedback?.reason || 'RETRIEVAL_INACCURATE');
  const [comment, setComment] = useState(message.feedback?.comment || '');
  const [expected, setExpected] = useState(message.feedback?.expected_answer || '');
  const [rating, setRating] = useState(message.feedback?.rating);
  const [saving, setSaving] = useState(false);

  const submit = async (next: 'UP' | 'DOWN') => {
    setSaving(true);
    try {
      await upsertMessageFeedback(conversationId, message.id, {
        rating: next,
        reason: next === 'DOWN' ? reason : undefined,
        comment: next === 'DOWN' ? comment : '',
        expected_answer: next === 'DOWN' ? expected : '',
      });
      setRating(next);
      setOpen(false);
      toast.success('已记录反馈');
    } catch (error) {
      toast.error(error instanceof Error ? error.message : '反馈提交失败，对话不受影响');
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="mt-2 text-xs">
      <Space>
        <Button size="small" type={rating === 'UP' ? 'primary' : 'text'} loading={saving} onClick={() => void submit('UP')}>
          有帮助
        </Button>
        <Button size="small" type={rating === 'DOWN' ? 'primary' : 'text'} danger={rating === 'DOWN'} onClick={() => setOpen((v) => !v)}>
          没帮助
        </Button>
      </Space>
      {open ? (
        <div className="mt-2 space-y-2">
          <Select className="w-full" value={reason} options={REASONS} onChange={setReason} />
          <Input.TextArea rows={2} value={comment} onChange={(e) => setComment(e.target.value)} placeholder="补充意见" />
          <Input.TextArea rows={2} value={expected} onChange={(e) => setExpected(e.target.value)} placeholder="你认为正确的回答" />
          <Button size="small" type="primary" loading={saving} onClick={() => void submit('DOWN')}>
            提交点踩
          </Button>
        </div>
      ) : null}
    </div>
  );
}
