import { HelpCircle, ListChecks, PauseCircle } from 'lucide-react';
import type { IntentStatus, TaskCandidate } from '@/types';

export function IntentStatusCard({
  status,
  onCancel,
  onSelectTask,
  onStartNew,
}: {
  status?: IntentStatus | null;
  onCancel?: () => void;
  onSelectTask?: (task: TaskCandidate) => void;
  onStartNew?: () => void;
}) {
  if (!status?.status_text && !status?.candidates?.length) return null;
  const pending =
    Boolean(status?.pending) ||
    status?.decision === 'INSUFFICIENT' ||
    status?.decision === 'AMBIGUOUS' ||
    status?.relation === 'AMBIGUOUS';
  const Icon = pending ? HelpCircle : status?.pending ? PauseCircle : ListChecks;
  return (
    <div className="mb-3 rounded-xl border border-slate-200 bg-slate-50 px-3 py-2 text-xs text-slate-600">
      <div className="flex items-center gap-2 font-medium text-slate-700">
        <Icon size={14} />
        <span>{status?.status_text || status?.clarification || '当前任务'}</span>
        {status?.decision || status?.relation ? (
          <span className="ml-auto font-normal text-slate-400">{status.relation || status.decision}</span>
        ) : null}
      </div>
      {status?.missing_slots?.length ? (
        <div className="mt-1 text-amber-700">待补：{status.missing_slots.join('、')}</div>
      ) : null}
      {status?.candidates?.length ? (
        <div className="mt-2 flex flex-wrap gap-1.5">
          {status.candidates.map((task) => (
            <button
              key={task.id}
              type="button"
              className="rounded-lg border border-indigo-200 bg-white px-2 py-1 text-[11px] text-indigo-700 hover:bg-indigo-50"
              onClick={() => onSelectTask?.(task)}
            >
              继续：{task.goal.slice(0, 24) || `任务 ${task.id}`}
            </button>
          ))}
          {onStartNew ? (
            <button
              type="button"
              className="rounded-lg px-2 py-1 text-[11px] text-slate-500 hover:underline"
              onClick={onStartNew}
            >
              开始新任务
            </button>
          ) : null}
        </div>
      ) : null}
      {pending && onCancel ? (
        <button type="button" className="mt-2 text-[11px] text-indigo-600 hover:underline" onClick={onCancel}>
          取消本次补充
        </button>
      ) : null}
    </div>
  );
}
