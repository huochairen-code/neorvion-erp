import { Collapse } from 'antd';
import type { ContextDebug } from '@/types';

function trimLabel(reasons: Array<Record<string, unknown>> | undefined) {
  if (!reasons?.length) return '未裁剪';
  return reasons
    .map((item) => String(item.step ?? item.detail ?? 'trim'))
    .join('、');
}

export function ContextDebugCard({ debug }: { debug?: ContextDebug | null }) {
  if (!debug) return null;
  const rewrite = debug.query_rewrite;
  const token = debug.token;
  return (
    <Collapse
      className="mb-3!"
      size="small"
      defaultActiveKey={['context']}
      items={[
        {
          key: 'context',
          label: '上下文调试',
          children: (
            <div className="space-y-1 text-xs text-slate-600">
              <div>当前任务 {debug.business_task_id ?? '无'} · {debug.task_relation ?? '-'} · {debug.task_type ?? '-'}</div>
              <div>本轮历史消息 {debug.history_message_count ?? 0} 条</div>
              <div>来源 {(debug.sources ?? []).join('、') || '本轮用户消息'}</div>
              <div>摘要 {debug.summary_used ? `v${debug.summary_version ?? '-'}` : '未使用'}</div>
              <div>
                Query Rewrite{' '}
                {rewrite?.triggered ? `${rewrite.reason} → ${rewrite.used_query ?? ''}` : '未触发'}
              </div>
              <div>
                Token 预算 {token?.window ?? '-'} · 已用 {token?.used ?? '-'} · 方法 {token?.method ?? 'estimate'}
              </div>
              <div>裁剪 {trimLabel(debug.trim_reasons)}</div>
              <div>
                长期记忆 {debug.memory_count ?? 0} 条
                {(debug.used_memory_ids ?? []).length
                  ? ` · id ${(debug.used_memory_ids ?? []).join(',')}`
                  : ''}
              </div>
            </div>
          ),
        },
      ]}
    />
  );
}
