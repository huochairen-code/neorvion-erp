import { Collapse, Tag } from 'antd';
import type { AgentRun, ToolRun } from '@/types';
import {
  agentGraphLabel,
  agentRunStatusLabel,
  agentTaskStatusLabel,
  hasVisibleAgentTrace,
} from '@/lib/runConnection';

const STOP_REASON_LABEL: Record<string, string> = {
  BUDGET_EXCEEDED: '策略终止：执行额度已用完',
  LOOP_DETECTED: '策略终止：检测到重复查询且没有新进展',
  RUN_TIMEOUT: '策略终止：任务执行时间已到',
  MODEL_TIMEOUT: '策略终止：模型响应超时',
  TOOL_TIMEOUT: '策略终止：工具调用超时',
  RETRY_EXHAUSTED: '策略终止：临时故障已重试到上限',
  CIRCUIT_OPEN: '策略终止：下游模型服务暂时不可用',
  CANCELLED: '任务已取消',
  RECOVERY_BLOCKED: '策略终止：任务无法安全恢复',
}

function policyStopReason(code: number, stopReason?: string | null) {
  if (stopReason && STOP_REASON_LABEL[stopReason]) return STOP_REASON_LABEL[stopReason]
  if (code === 42978 || code === 42974 || code === 42975 || code === 42976) return '策略终止：执行额度已用完'
  if (code === 42972 || code === 42979 || code === 42973) return '策略终止：工具调用次数已达上限'
  if (code === 42980) return '策略终止：检测到重复查询且没有新进展'
  if (code === 42983) return '策略终止：临时故障已重试到上限'
  if (code === 50482 || code === 50460 || code === 50472) return '策略终止：执行超时'
  if (code === 50384) return '策略终止：下游模型服务暂时不可用'
  if (code === 49900) return '任务已取消'
  if (code === 40986) return '策略终止：任务无法安全恢复'
  return `错误码：${code}`
}

function usageLine(run: AgentRun) {
  const parts: string[] = []
  if (run.total_duration_ms != null) parts.push(`耗时 ${run.total_duration_ms} ms`)
  if (run.model_calls != null) {
    parts.push(run.max_model_calls != null ? `模型 ${run.model_calls}/${run.max_model_calls}` : `模型 ${run.model_calls}`)
  }
  if (run.tool_calls != null) {
    parts.push(run.max_tool_calls != null ? `工具 ${run.tool_calls}/${run.max_tool_calls}` : `工具 ${run.tool_calls}`)
  }
  if (run.graph_steps != null) parts.push(`图步数 ${run.graph_steps}`)
  if (run.retry_attempts) parts.push(`重试 ${run.retry_attempts}`)
  if (run.prompt_tokens != null || run.completion_tokens != null) {
    const source = run.tokens_source === 'PROVIDER' ? '真实' : '未知来源'
    parts.push(`Token ${run.prompt_tokens ?? '-'} / ${run.completion_tokens ?? '-'}（${source}）`)
  }
  if (run.deadline_at) {
    const remain = Math.round((Date.parse(run.deadline_at) - Date.now()) / 1000)
    if (!Number.isNaN(remain)) parts.push(remain > 0 ? `剩余 ${remain}s` : '已到截止时间')
  }
  return parts
}

const LABELS: Record<string, string> = {
  single_agent: '单一 Agent',
  supervisor_agent: 'Supervisor',
  sales_agent: 'Sales Agent',
  inventory_agent: 'Inventory Agent',
  procurement_agent: 'Procurement Agent',
  knowledge_agent: 'Knowledge Agent',
};

function taskColor(status: string) {
  if (status === 'FAILED' || status === 'INTERRUPTED' || status === 'TIMED_OUT') return 'red';
  if (status === 'RUNNING') return 'blue';
  if (status === 'CANCELLED') return 'default';
  return 'green';
}

export function AgentExecutionPanel({ runs, toolRuns = [] }: { runs: AgentRun[]; toolRuns?: ToolRun[] }) {
  const visible = runs.filter(hasVisibleAgentTrace);
  if (!visible.length) return null;
  return (
    <Collapse
      className="copilot-agent-panel"
      size="small"
      defaultActiveKey={visible.map((run) => String(run.id))}
      items={visible.map((run) => {
        const title = agentGraphLabel(run.graph_type) || 'Agent 执行';
        const statusText = agentRunStatusLabel(run.status);
        return {
          key: String(run.id),
          label: (
            <span>
              {title}
              {statusText ? <Tag className="ml-2">{statusText}</Tag> : null}
            </span>
          ),
          children: (
            <div className="copilot-agent-details">
              {run.route_reason ? <div className="text-xs text-[color:var(--nv-text-secondary)]">{run.route_reason}</div> : null}
              {(() => {
                const stats = usageLine(run)
                return stats.length ? <div className="text-xs text-[color:var(--nv-text-secondary)]">{stats.join(' · ')}</div> : null
              })()}
              {run.request_id ? <div className="text-xs text-[color:var(--nv-text-secondary)]">Trace {run.request_id}</div> : null}
              {run.stop_reason || run.error_code ? (
                <div className="text-xs text-[color:var(--nv-error)]">{policyStopReason(run.error_code ?? 0, run.stop_reason)}</div>
              ) : null}
              {run.loop_kind ? <div className="text-xs text-[color:var(--nv-warning)]">循环类型：{run.loop_kind}</div> : null}
              {run.interrupt_reason === 'cancel_requested' ? (
                <div className="text-xs text-[color:var(--nv-text-secondary)]">取消请求已接收，正在停止后续调度</div>
              ) : null}
              {run.tasks.length ? (
                run.tasks.map((task) => {
                  const tools = toolRuns.filter((item) => item.agent_task_id === task.task_id);
                  return (
                    <div key={task.task_id} className="rounded-[var(--nv-radius-control)] border border-[color:var(--nv-border)] p-2 text-xs">
                      <div className="flex items-center justify-between">
                        <b>{LABELS[task.agent_name] ?? task.agent_name}</b>
                        <Tag color={taskColor(task.status)}>{agentTaskStatusLabel(task.status) || task.status}</Tag>
                      </div>
                      <div className="mt-1 text-[color:var(--nv-text-secondary)]">
                        工具 {task.tool_calls} · 证据 {task.evidence_count} · 模型 {task.model_calls} ·{' '}
                        {task.duration_ms ?? '-'} ms
                      </div>
                      {tools.length ? (
                        <div className="mt-1 text-[color:var(--nv-text-secondary)]">{tools.map((item) => item.tool_name).join('、')}</div>
                      ) : null}
                      {task.error_code ? <div className="mt-1 text-[color:var(--nv-error)]">错误码：{task.error_code}</div> : null}
                    </div>
                  );
                })
              ) : (
                <div className="text-xs text-[color:var(--nv-text-secondary)]">暂无已完成的 Agent 子任务。</div>
              )}
            </div>
          ),
        };
      })}
    />
  );
}
