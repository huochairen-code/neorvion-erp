import { jsx as _jsx, jsxs as _jsxs } from "react/jsx-runtime";
import { memo } from 'react';
import { SafeMarkdown } from '@/components/SafeMarkdown';
import { ToolRunCard } from '@/components/ToolRunCard';
import { EvidenceCard } from '@/components/EvidenceCard';
import { AgentExecutionPanel } from '@/components/AgentExecutionPanel';
import { ContextDebugCard } from '@/components/ContextDebugCard';
import { SkillRunCard } from '@/components/SkillRunCard';
import { IntentStatusCard } from '@/components/IntentStatusCard';
import { MessageFeedback } from '@/components/MessageFeedback';
import { canRetryMessage, hasRunnableDetails, hasVisibleAgentTrace, runStatusHint, runStatusLabel, } from '@/lib/runConnection';
export const ChatMessage = memo(function ChatMessage({ message, conversationId, onCancelIntent, onRetry, onReconnect, onCancelRun, onViewRun, onSelectTask, onStartNewTask, }) {
    const isUser = message.role === 'user';
    const retryAllowed = canRetryMessage(message);
    const statusText = runStatusLabel({
        status: message.status,
        connection: message.connection_state,
        debugExecution: message.debug_execution,
        interruptReason: message.interrupt_reason,
        cancelRequested: message.interrupt_reason === 'cancel_requested',
        reconnectAttempt: message.connection_attempt,
        reconnectMaxAttempts: message.connection_max_attempts,
        graphType: message.agent_runs?.[0]?.graph_type,
    });
    const hint = runStatusHint({
        status: message.status,
        canRetry: retryAllowed,
        retryDeniedReason: message.retry_denied_reason,
    });
    const showDots = message.status === 'RUNNING' &&
        !message.content &&
        (message.connection_state === 'CONNECTED' ||
            message.connection_state === 'CONNECTING' ||
            message.connection_state == null);
    const abnormal = ['FAILED', 'INTERRUPTED', 'TIMED_OUT', 'CANCELLED'].includes(message.status);
    const interrupted = message.status === 'INTERRUPTED';
    const connectionFailed = message.status === 'RUNNING' &&
        (message.connection_state === 'RECONNECT_FAILED' || message.connection_state === 'DISCONNECTED');
    const visibleRuns = (message.agent_runs ?? []).filter(hasVisibleAgentTrace);
    const showDetails = !interrupted && hasRunnableDetails(message);
    const showReconnect = connectionFailed && (message.can_reconnect || message.status === 'RUNNING') && onReconnect;
    const showRetry = abnormal && retryAllowed && onRetry;
    const showCancel = connectionFailed && message.can_cancel && onCancelRun;
    const showViewRun = (abnormal || connectionFailed) && showDetails && onViewRun;
    return (_jsx("div", { className: `copilot-fade flex ${isUser ? 'justify-end' : 'justify-start'}`, children: _jsx("div", { className: `min-w-0 ${isUser ? 'max-w-[85%]' : 'w-full max-w-full'}`, children: isUser ? (_jsx("div", { className: "rounded-[var(--nv-radius-composer)] bg-[var(--nv-bg-selected)] px-4 py-3 text-[15px] leading-7 text-[color:var(--nv-text-primary)]", children: _jsx("div", { className: "whitespace-pre-wrap break-words", children: message.content }) })) : (_jsxs("div", { children: [statusText && (message.status === 'RUNNING' || abnormal) ? (_jsx("div", { className: `mb-1 text-sm ${abnormal || message.connection_state === 'RECONNECT_FAILED' ? 'text-rose-500' : 'text-[color:var(--nv-primary)]'}`, children: statusText })) : null, hint ? _jsx("div", { className: "mb-2 text-xs text-[color:var(--nv-text-secondary)]", children: hint }) : null, _jsxs("div", { id: showDetails ? `copilot-run-detail-${message.id}` : undefined, children: [!interrupted ? (_jsx(IntentStatusCard, { status: message.intent_status, onCancel: onCancelIntent, onSelectTask: onSelectTask, onStartNew: onStartNewTask })) : null, !interrupted ? _jsx(SkillRunCard, { runs: message.skill_runs ?? [] }) : null, !interrupted ? _jsx(AgentExecutionPanel, { runs: visibleRuns, toolRuns: message.tool_runs }) : null, !interrupted ? _jsx(ContextDebugCard, { debug: message.context_debug }) : null, !interrupted && message.tool_runs.length ? _jsx(ToolRunCard, { runs: message.tool_runs }) : null, message.analysis_status && message.status === 'RUNNING' ? _jsx("div", { className: "mb-2 text-xs text-[color:var(--nv-primary)]", children: message.analysis_status }) : null, message.content ? _jsx(SafeMarkdown, { text: message.content }) : null, !interrupted ? _jsx(EvidenceCard, { items: message.evidences ?? [] }) : null, !interrupted ? _jsx(MessageFeedback, { conversationId: conversationId ?? null, message: message }) : null] }), showDots ? (_jsxs("div", { className: "flex items-center gap-1 py-2 text-[color:var(--nv-primary)]", children: [_jsx("span", { className: "copilot-dot h-1.5 w-1.5 rounded-full bg-current" }), _jsx("span", { className: "copilot-dot h-1.5 w-1.5 rounded-full bg-current" }), _jsx("span", { className: "copilot-dot h-1.5 w-1.5 rounded-full bg-current" })] })) : null, showReconnect || showRetry || showCancel || showViewRun ? (_jsxs("div", { className: "mt-2 flex flex-wrap gap-3", children: [showReconnect ? (_jsx("button", { type: "button", onClick: onReconnect, className: "text-xs font-medium text-[color:var(--nv-primary)] hover:underline", children: "\u91CD\u65B0\u8FDE\u63A5" })) : null, showRetry ? (_jsx("button", { type: "button", onClick: onRetry, className: "text-xs font-medium text-[color:var(--nv-primary)] hover:underline", children: "\u91CD\u65B0\u53D1\u9001" })) : null, showViewRun ? (_jsx("button", { type: "button", onClick: onViewRun, className: "text-xs font-medium text-[color:var(--nv-primary)] hover:underline", children: "\u67E5\u770B\u8FD0\u884C\u8BE6\u60C5" })) : null, showCancel ? (_jsx("button", { type: "button", onClick: onCancelRun, className: "text-xs font-medium text-rose-500 hover:underline", children: "\u53D6\u6D88\u4EFB\u52A1" })) : null] })) : null] })) }) }));
});
