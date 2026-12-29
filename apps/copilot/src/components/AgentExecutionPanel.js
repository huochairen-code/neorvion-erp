import { jsx as _jsx, jsxs as _jsxs } from "react/jsx-runtime";
import { Collapse, Tag } from 'antd';
import { agentGraphLabel, agentRunStatusLabel, agentTaskStatusLabel, hasVisibleAgentTrace, } from '@/lib/runConnection';
const STOP_REASON_LABEL = {
    BUDGET_EXCEEDED: '策略终止：执行额度已用完',
    LOOP_DETECTED: '策略终止：检测到重复查询且没有新进展',
    RUN_TIMEOUT: '策略终止：任务执行时间已到',
    MODEL_TIMEOUT: '策略终止：模型响应超时',
    TOOL_TIMEOUT: '策略终止：工具调用超时',
    RETRY_EXHAUSTED: '策略终止：临时故障已重试到上限',
    CIRCUIT_OPEN: '策略终止：下游模型服务暂时不可用',
    CANCELLED: '任务已取消',
    RECOVERY_BLOCKED: '策略终止：任务无法安全恢复',
};
function policyStopReason(code, stopReason) {
    if (stopReason && STOP_REASON_LABEL[stopReason])
        return STOP_REASON_LABEL[stopReason];
    if (code === 42978 || code === 42974 || code === 42975 || code === 42976)
        return '策略终止：执行额度已用完';
    if (code === 42972 || code === 42979 || code === 42973)
        return '策略终止：工具调用次数已达上限';
    if (code === 42980)
        return '策略终止：检测到重复查询且没有新进展';
    if (code === 42983)
        return '策略终止：临时故障已重试到上限';
    if (code === 50482 || code === 50460 || code === 50472)
        return '策略终止：执行超时';
    if (code === 50384)
        return '策略终止：下游模型服务暂时不可用';
    if (code === 49900)
        return '任务已取消';
    if (code === 40986)
        return '策略终止：任务无法安全恢复';
    return `错误码：${code}`;
}
function usageLine(run) {
    const parts = [];
    if (run.total_duration_ms != null)
        parts.push(`耗时 ${run.total_duration_ms} ms`);
    if (run.model_calls != null) {
        parts.push(run.max_model_calls != null ? `模型 ${run.model_calls}/${run.max_model_calls}` : `模型 ${run.model_calls}`);
    }
    if (run.tool_calls != null) {
        parts.push(run.max_tool_calls != null ? `工具 ${run.tool_calls}/${run.max_tool_calls}` : `工具 ${run.tool_calls}`);
    }
    if (run.graph_steps != null)
        parts.push(`图步数 ${run.graph_steps}`);
    if (run.retry_attempts)
        parts.push(`重试 ${run.retry_attempts}`);
    if (run.prompt_tokens != null || run.completion_tokens != null) {
        const source = run.tokens_source === 'PROVIDER' ? '真实' : '未知来源';
        parts.push(`Token ${run.prompt_tokens ?? '-'} / ${run.completion_tokens ?? '-'}（${source}）`);
    }
    if (run.deadline_at) {
        const remain = Math.round((Date.parse(run.deadline_at) - Date.now()) / 1000);
        if (!Number.isNaN(remain))
            parts.push(remain > 0 ? `剩余 ${remain}s` : '已到截止时间');
    }
    return parts;
}
const LABELS = {
    single_agent: '单一 Agent',
    supervisor_agent: 'Supervisor',
    sales_agent: 'Sales Agent',
    inventory_agent: 'Inventory Agent',
    procurement_agent: 'Procurement Agent',
    knowledge_agent: 'Knowledge Agent',
};
function taskColor(status) {
    if (status === 'FAILED' || status === 'INTERRUPTED' || status === 'TIMED_OUT')
        return 'red';
    if (status === 'RUNNING')
        return 'blue';
    if (status === 'CANCELLED')
        return 'default';
    return 'green';
}
export function AgentExecutionPanel({ runs, toolRuns = [] }) {
    const visible = runs.filter(hasVisibleAgentTrace);
    if (!visible.length)
        return null;
    return (_jsx(Collapse, { className: "copilot-agent-panel", size: "small", defaultActiveKey: visible.map((run) => String(run.id)), items: visible.map((run) => {
            const title = agentGraphLabel(run.graph_type) || 'Agent 执行';
            const statusText = agentRunStatusLabel(run.status);
            return {
                key: String(run.id),
                label: (_jsxs("span", { children: [title, statusText ? _jsx(Tag, { className: "ml-2", children: statusText }) : null] })),
                children: (_jsxs("div", { className: "copilot-agent-details", children: [run.route_reason ? _jsx("div", { className: "text-xs text-[color:var(--nv-text-secondary)]", children: run.route_reason }) : null, (() => {
                            const stats = usageLine(run);
                            return stats.length ? _jsx("div", { className: "text-xs text-[color:var(--nv-text-secondary)]", children: stats.join(' · ') }) : null;
                        })(), run.request_id ? _jsxs("div", { className: "text-xs text-[color:var(--nv-text-secondary)]", children: ["Trace ", run.request_id] }) : null, run.stop_reason || run.error_code ? (_jsx("div", { className: "text-xs text-[color:var(--nv-error)]", children: policyStopReason(run.error_code ?? 0, run.stop_reason) })) : null, run.loop_kind ? _jsxs("div", { className: "text-xs text-[color:var(--nv-warning)]", children: ["\u5FAA\u73AF\u7C7B\u578B\uFF1A", run.loop_kind] }) : null, run.interrupt_reason === 'cancel_requested' ? (_jsx("div", { className: "text-xs text-[color:var(--nv-text-secondary)]", children: "\u53D6\u6D88\u8BF7\u6C42\u5DF2\u63A5\u6536\uFF0C\u6B63\u5728\u505C\u6B62\u540E\u7EED\u8C03\u5EA6" })) : null, run.tasks.length ? (run.tasks.map((task) => {
                            const tools = toolRuns.filter((item) => item.agent_task_id === task.task_id);
                            return (_jsxs("div", { className: "rounded-[var(--nv-radius-control)] border border-[color:var(--nv-border)] p-2 text-xs", children: [_jsxs("div", { className: "flex items-center justify-between", children: [_jsx("b", { children: LABELS[task.agent_name] ?? task.agent_name }), _jsx(Tag, { color: taskColor(task.status), children: agentTaskStatusLabel(task.status) || task.status })] }), _jsxs("div", { className: "mt-1 text-[color:var(--nv-text-secondary)]", children: ["\u5DE5\u5177 ", task.tool_calls, " \u00B7 \u8BC1\u636E ", task.evidence_count, " \u00B7 \u6A21\u578B ", task.model_calls, " \u00B7", ' ', task.duration_ms ?? '-', " ms"] }), tools.length ? (_jsx("div", { className: "mt-1 text-[color:var(--nv-text-secondary)]", children: tools.map((item) => item.tool_name).join('、') })) : null, task.error_code ? _jsxs("div", { className: "mt-1 text-[color:var(--nv-error)]", children: ["\u9519\u8BEF\u7801\uFF1A", task.error_code] }) : null] }, task.task_id));
                        })) : (_jsx("div", { className: "text-xs text-[color:var(--nv-text-secondary)]", children: "\u6682\u65E0\u5DF2\u5B8C\u6210\u7684 Agent \u5B50\u4EFB\u52A1\u3002" }))] })),
            };
        }) }));
}
