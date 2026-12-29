import { jsx as _jsx, jsxs as _jsxs } from "react/jsx-runtime";
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Skeleton } from 'antd';
import { AlertCircle, RotateCcw, X } from 'lucide-react';
import { useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import { useLocation, useNavigate, useParams } from 'react-router-dom';
import { cancelChatRun, streamChat, subscribeChatRun } from '@/api/chat';
import { discoverRunnableSkills } from '@/api/ecosystem';
import { cancelConversationTask, createConversation, focusConversationTask, getConversation } from '@/api/conversations';
import { getCurrentIdentity, listProposals } from '@/api/proposals';
import { ChatComposer } from '@/components/ChatComposer';
import { ChatEmptyState } from '@/components/ChatEmptyState';
import { ChatMessage } from '@/components/ChatMessage';
import { ProposalCard } from '@/components/ProposalCard';
import { composeVisibleMessages, originalUserForRetry, pendingUserMessage, restoreSubscribeAfter, seedConversationWithUser, turnHasTerminalAssistant, visibleMessageKey, } from '@/lib/chatMessages';
import { canRetryMessage, hasRunnableDetails, isHeartbeatEvent, isTerminalMessageStatus, isTerminalSseEvent, listenWithReconnect, reconnectBudgetKey, rememberEventSeq, resetReconnectBudget, acceptsRunEvent, SSE_MAX_RECONNECT_ATTEMPTS, } from '@/lib/runConnection';
import { createStreamFrameQueue, shouldApplyStreamEvent } from '@/lib/streamUi';
import { useCopilotStore } from '@/store';
function requestId() {
    return crypto.randomUUID().replaceAll('-', '');
}
export function CopilotPage() {
    const location = useLocation();
    const navigate = useNavigate();
    const params = useParams();
    const query = useQueryClient();
    const tenantId = useCopilotStore((s) => s.tenantId);
    const controller = useCopilotStore((s) => s.controller);
    const setController = useCopilotStore((s) => s.setController);
    const selected = useCopilotStore((s) => s.selectedId);
    const setSelected = useCopilotStore((s) => s.setSelectedId);
    const routeConversationId = params.conversationId ? Number(params.conversationId) : null;
    const [input, setInput] = useState(() => String(location.state?.initialInput ?? ''));
    const [lastMessage, setLastMessage] = useState('');
    const [draft, setDraft] = useState('');
    const [tools, setTools] = useState([]);
    const [evidences, setEvidences] = useState([]);
    const [analysisStatus, setAnalysisStatus] = useState('');
    const [agentRun, setAgentRun] = useState(null);
    const [skillRuns, setSkillRuns] = useState([]);
    const [intentStatus, setIntentStatus] = useState(null);
    const [contextDebug, setContextDebug] = useState(null);
    const [activeTask, setActiveTask] = useState(null);
    const [taskAction, setTaskAction] = useState();
    const [explicitTaskId, setExplicitTaskId] = useState();
    const [error, setError] = useState('');
    const [running, setRunning] = useState(false);
    const [skillMode, setSkillMode] = useState('NONE');
    const [skillKey, setSkillKey] = useState();
    const [pendingUser, setPendingUser] = useState(null);
    const [retryTarget, setRetryTarget] = useState(null);
    const [pendingFromIndex, setPendingFromIndex] = useState(0);
    const [pendingConversationId, setPendingConversationId] = useState(null);
    const [connection, setConnection] = useState('DISCONNECTED');
    const [cancelRequested, setCancelRequested] = useState(false);
    const [reconnectGeneration, setReconnectGeneration] = useState(0);
    const [reconnectAttempt, setReconnectAttempt] = useState(0);
    const scroller = useRef(null);
    const bottom = useRef(null);
    const autoScroll = useRef(true);
    const scrollFrame = useRef(0);
    const runRef = useRef('');
    const pickerTenant = useRef(null);
    const queueRef = useRef(null);
    const selectedRef = useRef(selected);
    const pendingConversationRef = useRef(pendingConversationId);
    const sendInFlightRef = useRef(false);
    const liveMessageIdRef = useRef(null);
    const seenSeqRef = useRef(new Set());
    const terminalRef = useRef(false);
    const lastProgressRef = useRef(Date.now());
    const restoredMessageRef = useRef(null);
    useLayoutEffect(() => {
        selectedRef.current = selected;
        pendingConversationRef.current = pendingConversationId;
    }, [selected, pendingConversationId]);
    useEffect(() => {
        if (routeConversationId && Number.isFinite(routeConversationId) && routeConversationId !== selected) {
            setSelected(routeConversationId);
        }
    }, [routeConversationId, selected, setSelected]);
    useEffect(() => {
        if (selected != null && location.pathname === '/chat') {
            navigate(`/chat/${selected}`, { replace: true });
        }
    }, [location.pathname, navigate, selected]);
    const create = useMutation({
        mutationFn: () => createConversation(),
        onSuccess: (row) => {
            void query.invalidateQueries({ queryKey: ['tenant', tenantId, 'copilot-conversations'] });
            navigate(`/chat/${row.id}`);
        },
    });
    const identity = useQuery({
        queryKey: ['tenant', tenantId, 'copilot-current-identity'],
        queryFn: ({ signal }) => getCurrentIdentity(signal),
        enabled: tenantId != null,
    });
    const canViewContextDebug = Boolean(identity.data?.permissions.includes('copilot:governance:read'));
    const detail = useQuery({
        queryKey: ['tenant', tenantId, 'copilot-conversation', selected],
        queryFn: ({ signal }) => getConversation(selected, signal),
        enabled: selected != null,
    });
    useEffect(() => {
        setActiveTask(detail.data?.active_task ?? null);
    }, [detail.data?.active_task, selected]);
    const proposals = useQuery({
        queryKey: ['tenant', tenantId, 'action-proposals', selected],
        queryFn: ({ signal }) => listProposals(signal, selected),
        enabled: selected != null,
    });
    const skillCatalog = useQuery({
        queryKey: ['tenant', tenantId, 'runnable-skill-catalog'],
        queryFn: ({ signal }) => discoverRunnableSkills(signal),
        enabled: tenantId != null,
    });
    useEffect(() => {
        if (!skillCatalog.data || pickerTenant.current === tenantId)
            return;
        pickerTenant.current = tenantId;
        setSkillKey(undefined);
        setSkillMode(skillCatalog.data.default_mode);
    }, [skillCatalog.data, tenantId]);
    const pendingForThisChat = pendingUser != null && (pendingConversationId == null || pendingConversationId === selected)
        ? pendingUser
        : null;
    const runningAssistant = useMemo(() => [...(detail.data?.messages ?? [])]
        .reverse()
        .find((item) => item.role === 'assistant' && item.status === 'RUNNING') ?? null, [detail.data?.messages]);
    useEffect(() => {
        return () => {
            queueRef.current?.close();
            useCopilotStore.getState().controller?.abort();
            if (scrollFrame.current)
                cancelAnimationFrame(scrollFrame.current);
        };
    }, []);
    useEffect(() => {
        if (pendingConversationId != null && selected != null && selected !== pendingConversationId) {
            queueRef.current?.close();
            useCopilotStore.getState().controller?.abort();
        }
    }, [pendingConversationId, selected]);
    useEffect(() => {
        if (connection !== 'CONNECTED' && connection !== 'WAITING_TOO_LONG')
            return;
        const timer = window.setInterval(() => {
            if (Date.now() - lastProgressRef.current >= 30_000) {
                setConnection('WAITING_TOO_LONG');
            }
        }, 1000);
        return () => window.clearInterval(timer);
    }, [connection]);
    useEffect(() => {
        const live = runningAssistant;
        if (sendInFlightRef.current || live == null || selected == null)
            return;
        const abort = new AbortController();
        const guard = `restore-${live.id}-${reconnectGeneration}`;
        const budgetKey = reconnectBudgetKey(selected, live.id);
        const queue = createStreamFrameQueue({
            onEvent: (event) => handleEvent(event, guard),
        });
        runRef.current = guard;
        seenSeqRef.current = new Set();
        terminalRef.current = false;
        liveMessageIdRef.current = live.id;
        lastProgressRef.current = Date.now();
        restoredMessageRef.current = live.id;
        queueRef.current?.close();
        queueRef.current = queue;
        setController(abort);
        setPendingConversationId(selected);
        setDraft(live.content || '');
        setTools(live.tool_runs ?? []);
        setEvidences(live.evidences ?? []);
        setAgentRun(live.agent_runs?.[0] ?? null);
        setSkillRuns(live.skill_runs ?? []);
        setIntentStatus(live.intent_status ?? null);
        setContextDebug(canViewContextDebug ? live.context_debug ?? null : null);
        setRunning(true);
        setConnection('CONNECTING');
        void listenWithReconnect({
            signal: abort.signal,
            budgetKey,
            shouldRetry: () => !terminalRef.current && !abort.signal.aborted,
            onState: setConnection,
            onAttempt: (attempt) => setReconnectAttempt(attempt),
            subscribe: (signal) => subscribeChatRun({
                conversationId: selected,
                messageId: live.id,
                after: restoreSubscribeAfter(seenSeqRef.current, live.snapshot_event_seq),
                signal,
                onEvent: (event) => {
                    queue.push(event);
                },
            }),
        }).finally(() => {
            if (!abort.signal.aborted) {
                queue.flush();
            }
            queue.close();
            if (queueRef.current === queue)
                queueRef.current = null;
            if (runRef.current === guard) {
                setRunning(false);
                setController(null);
                if (!abort.signal.aborted && terminalRef.current) {
                    void query.invalidateQueries({
                        queryKey: ['tenant', tenantId, 'copilot-conversation', selected],
                    });
                }
            }
        });
        return () => {
            abort.abort();
        };
    }, [query, runningAssistant?.id, selected, tenantId, reconnectGeneration]);
    const visible = useMemo(() => {
        const messages = detail.data?.messages ?? [];
        return composeVisibleMessages({
            messages,
            pendingUser: pendingForThisChat,
            pendingFromIndex,
            showLiveAssistant: (pendingForThisChat != null &&
                !turnHasTerminalAssistant(messages, pendingFromIndex)) ||
                runningAssistant != null || (running && retryTarget != null),
            draft,
            tools,
            evidences,
            analysisStatus,
            agentRun,
            skillRuns,
            intentStatus,
            contextDebug: canViewContextDebug ? contextDebug : null,
            connectionState: connection,
            connectionAttempt: reconnectAttempt,
            connectionMaxAttempts: SSE_MAX_RECONNECT_ATTEMPTS,
        });
    }, [
        agentRun,
        analysisStatus,
        connection,
        detail.data?.messages,
        draft,
        evidences,
        pendingForThisChat,
        pendingFromIndex,
        running,
        retryTarget,
        tools,
        skillRuns,
        intentStatus,
        contextDebug,
        canViewContextDebug,
        reconnectAttempt,
    ]);
    useEffect(() => {
        if (!autoScroll.current || scrollFrame.current)
            return;
        scrollFrame.current = requestAnimationFrame(() => {
            scrollFrame.current = 0;
            const el = scroller.current;
            if (!el || !autoScroll.current)
                return;
            el.scrollTop = el.scrollHeight;
        });
    }, [agentRun, draft, pendingForThisChat, running, skillRuns, tools, visible.length]);
    const handleEvent = (item, guard) => {
        if (!shouldApplyStreamEvent({
            runId: guard,
            activeRunId: runRef.current,
            pendingConversationId: pendingConversationRef.current,
            selectedConversationId: selectedRef.current,
        })) {
            return;
        }
        if (isHeartbeatEvent(item.event) || item.event === 'run_status') {
            lastProgressRef.current = Date.now();
            setConnection((state) => state === 'WAITING_TOO_LONG' || state === 'RECONNECT_FAILED' ? state : 'CONNECTED');
            return;
        }
        const seq = item.data.sequence ?? item.data.event_id;
        if (!rememberEventSeq(seenSeqRef.current, seq))
            return;
        // 数据库终态是权威结果；同一 Run 的迟到帧或历史 replay 不得重建草稿和补参卡片。
        if (!acceptsRunEvent(terminalRef.current))
            return;
        const data = item.data;
        const messageId = Number(data.message_id ?? 0);
        if (messageId > 0)
            liveMessageIdRef.current = messageId;
        if (item.event === 'replay_gap') {
            setAnalysisStatus('部分实时事件已过期，已按当前答案快照继续');
            return;
        }
        if (!isHeartbeatEvent(item.event) && !isTerminalSseEvent(item.event)) {
            lastProgressRef.current = Date.now();
            setConnection('CONNECTED');
        }
        if (isTerminalSseEvent(item.event)) {
            const eventStatus = String(data.status ?? (item.event === 'done' ? 'COMPLETED' : 'FAILED'));
            terminalRef.current = isTerminalMessageStatus(eventStatus);
            if (terminalRef.current && eventStatus !== 'COMPLETED') {
                setIntentStatus(null);
                setAnalysisStatus('');
            }
            const targetId = messageId > 0 ? messageId : liveMessageIdRef.current;
            if (terminalRef.current && selectedRef.current != null && targetId != null && targetId > 0) {
                const key = ['tenant', tenantId, 'copilot-conversation', selectedRef.current];
                query.setQueryData(key, (old) => {
                    if (!old)
                        return old;
                    return {
                        ...old,
                        messages: old.messages.map((row) => row.id === targetId
                            ? isTerminalMessageStatus(row.status) ? row : {
                                ...row,
                                status: eventStatus || row.status,
                                content: String(data.answer ?? row.content),
                                can_retry: data.can_retry == null ? row.can_retry : Boolean(data.can_retry),
                                can_reconnect: data.can_reconnect == null ? row.can_reconnect : Boolean(data.can_reconnect),
                                can_cancel: data.can_cancel == null ? row.can_cancel : Boolean(data.can_cancel),
                                intent_status: eventStatus && eventStatus !== 'COMPLETED' ? null : row.intent_status,
                                interrupt_reason: data.reason != null ? String(data.reason) : row.interrupt_reason,
                                live: false,
                            }
                            : row),
                    };
                });
            }
        }
        if (item.event === 'skill_selected' || item.event === 'skill_start') {
            setSkillRuns((value) => {
                const id = Number(data.skill_run_id ?? 0);
                const next = {
                    id,
                    skill_id: Number(data.skill_id ?? 0),
                    skill_key: String(data.skill_key ?? ''),
                    skill_name: String(data.skill_name ?? ''),
                    skill_version: Number(data.skill_version ?? 0),
                    status: item.event === 'skill_start' ? 'RUNNING' : 'SELECTED',
                    selection_method: String(data.selection_method ?? '') || null,
                    selection_reason: String(data.selection_reason ?? '') || null,
                    plan_id: Number(data.plan_id ?? 0) || null,
                    plan_step_key: String(data.step_key ?? '') || null,
                    loaded_resources: value.find((row) => row.id === id)?.loaded_resources ?? [],
                    safe_error: null,
                };
                return [...value.filter((row) => row.id !== id), next];
            });
        }
        if (item.event === 'skill_input_required') {
            setSkillRuns([{
                    id: 0,
                    skill_id: 0,
                    skill_key: String(data.skill_key ?? ''),
                    skill_name: String(data.skill_key ?? '参数补全'),
                    skill_version: 0,
                    status: String(data.status ?? 'COLLECTING_INPUT'),
                    selection_method: null,
                    missing_fields: Array.isArray(data.missing_fields) ? data.missing_fields.map(String) : [],
                    loaded_resources: [],
                    safe_error: null,
                }]);
        }
        if (item.event === 'skill_resource_loaded') {
            setSkillRuns((value) => value.map((run) => ({
                ...run,
                loaded_resources: [...new Set([...run.loaded_resources, String(data.resource_path ?? '')])].filter(Boolean),
            })));
        }
        if (item.event === 'skill_done' || item.event === 'skill_error' || item.event === 'skill_plan_done' || item.event === 'skill_plan_error') {
            setSkillRuns((value) => value.map((run) => ({
                ...run,
                status: item.event === 'skill_done' || item.event === 'skill_plan_done' ? String(data.status ?? 'SUCCEEDED') : 'FAILED',
                safe_error: item.event === 'skill_error' || item.event === 'skill_plan_error' ? String(data.message ?? 'Skill 执行失败') : null,
            })));
        }
        if (item.event === 'intent_resolved' || item.event === 'intent_clarification') {
            setIntentStatus({
                resolution_id: String(data.resolution_id ?? ''),
                status_text: String(data.status_text ?? data.clarification ?? ''),
                decision: String(data.decision ?? ''),
                intents: Array.isArray(data.intents) ? data.intents.map(String) : [],
                problem_types: Array.isArray(data.problem_types) ? data.problem_types.map(String) : [],
                missing_slots: Array.isArray(data.missing_slots) ? data.missing_slots.map(String) : [],
                pending: Boolean(data.pending) || data.status === 'COLLECTING' || data.status === 'CLARIFY',
                clarification: data.clarification ? String(data.clarification) : null,
                agents: Array.isArray(data.agents) ? data.agents.map(String) : [],
                skills: Array.isArray(data.skills) ? data.skills.map(String) : [],
                mode: data.mode ? String(data.mode) : undefined,
                relation: data.relation ? String(data.relation) : undefined,
                business_task_id: data.business_task_id == null ? null : Number(data.business_task_id),
                candidates: Array.isArray(data.candidates)
                    ? data.candidates.map((row) => ({
                        id: Number(row.id),
                        status: String(row.status ?? ''),
                        goal: String(row.goal ?? ''),
                        task_type: String(row.task_type ?? ''),
                        version: Number(row.version ?? 1),
                    }))
                    : undefined,
            });
        }
        if (item.event === 'context_debug' && canViewContextDebug) {
            setContextDebug({
                schema_version: data.schema_version ? String(data.schema_version) : undefined,
                business_task_id: data.business_task_id == null ? null : Number(data.business_task_id),
                task_relation: data.task_relation ? String(data.task_relation) : undefined,
                task_type: data.task_type ? String(data.task_type) : undefined,
                history_message_count: data.history_message_count == null ? undefined : Number(data.history_message_count),
                sources: Array.isArray(data.sources) ? data.sources.map(String) : [],
                summary_used: Boolean(data.summary_used),
                summary_version: data.summary_version == null ? null : Number(data.summary_version),
                query_rewrite: data.query_rewrite && typeof data.query_rewrite === 'object' ? data.query_rewrite : undefined,
                token: data.token && typeof data.token === 'object' ? data.token : undefined,
                trim_reasons: Array.isArray(data.trim_reasons) ? data.trim_reasons : [],
                used_memory_ids: Array.isArray(data.used_memory_ids) ? data.used_memory_ids.map(Number) : [],
                used_memory_versions: Array.isArray(data.used_memory_versions) ? data.used_memory_versions.map(Number) : [],
                memory_count: data.memory_count == null ? undefined : Number(data.memory_count),
                stage: data.stage ? String(data.stage) : undefined,
            });
        }
        if (item.event === 'task_resolved') {
            setIntentStatus((value) => ({
                ...(value ?? {}),
                status_text: String(data.status_text ?? data.clarification ?? value?.status_text ?? ''),
                relation: String(data.relation ?? ''),
                business_task_id: data.business_task_id == null ? null : Number(data.business_task_id),
                pending: String(data.relation ?? '') === 'AMBIGUOUS',
                clarification: data.clarification ? String(data.clarification) : value?.clarification ?? null,
                candidates: Array.isArray(data.candidates)
                    ? data.candidates.map((row) => ({
                        id: Number(row.id),
                        status: String(row.status ?? ''),
                        goal: String(row.goal ?? ''),
                        task_type: String(row.task_type ?? ''),
                        version: Number(row.version ?? 1),
                    }))
                    : value?.candidates,
            }));
            const taskId = data.business_task_id == null ? null : Number(data.business_task_id);
            if (taskId) {
                setActiveTask((current) => current && current.id === taskId
                    ? { ...current, version: Number(data.task_version ?? current.version) }
                    : current);
            }
        }
        if (item.event === 'analysis_status')
            setAnalysisStatus(String(data.message ?? ''));
        if (item.event === 'agent_route')
            setAgentRun({
                id: String(data.agent_run_id ?? 'live'),
                graph_type: String(data.mode ?? '').toUpperCase() === 'MULTI' ? 'MULTI_AGENT' : 'SINGLE_AGENT',
                status: 'RUNNING',
                route_reason: String(data.reason ?? ''),
                total_duration_ms: null,
                tasks: [],
            });
        if (item.event === 'agent_start')
            setAgentRun((value) => {
                const task = {
                    agent_name: String(data.agent_name ?? ''),
                    task_id: String(data.agent_task_id ?? ''),
                    status: 'RUNNING',
                    duration_ms: null,
                    model_calls: 0,
                    tool_calls: 0,
                    evidence_count: 0,
                    error_code: null,
                };
                return value
                    ? { ...value, tasks: [...value.tasks.filter((x) => x.task_id !== task.task_id), task] }
                    : {
                        id: String(data.agent_run_id ?? 'live'),
                        graph_type: 'MULTI_AGENT',
                        status: 'RUNNING',
                        route_reason: null,
                        total_duration_ms: null,
                        tasks: [task],
                    };
            });
        if (item.event === 'agent_end' || item.event === 'agent_error')
            setAgentRun((value) => value
                ? {
                    ...value,
                    status: item.event === 'agent_error' ? 'DEGRADED' : value.status,
                    tasks: value.tasks.map((x) => x.task_id === String(data.agent_task_id ?? '')
                        ? {
                            ...x,
                            status: item.event === 'agent_error' ? 'FAILED' : 'SUCCEEDED',
                            duration_ms: Number(data.duration_ms ?? 0) || null,
                            model_calls: Number(data.model_calls ?? 0),
                            tool_calls: Number(data.tool_calls ?? 0),
                            evidence_count: Number(data.evidence_count ?? 0),
                            error_code: Number(data.error_code ?? 0) || null,
                        }
                        : x),
                }
                : value);
        if (item.event === 'message')
            setDraft((value) => value + String(data.delta ?? ''));
        if (item.event === 'tool_start') {
            setTools((value) => [
                ...value,
                {
                    id: -value.length - 1,
                    message_id: Number(data.message_id ?? 0),
                    tool_call_id: String(data.tool_call_id ?? ''),
                    tool_name: String(data.name ?? ''),
                    status: 'RUNNING',
                    duration_ms: null,
                    input_summary: String(data.input_summary ?? ''),
                    output_summary: null,
                    error_code: null,
                    created_at: '',
                    completed_at: null,
                },
            ]);
        }
        if (item.event === 'tool_end' || item.event === 'tool_error') {
            setTools((value) => value.map((run) => run.tool_call_id === data.tool_call_id
                ? {
                    ...run,
                    status: item.event === 'tool_end' ? 'SUCCEEDED' : 'FAILED',
                    duration_ms: Number(data.duration_ms ?? 0) || null,
                    output_summary: String(data.message ?? data.summary ?? '查询完成'),
                    error_code: Number(data.code ?? 0) || null,
                }
                : run));
        }
        if (item.event === 'error')
            setError(String(data.message ?? '生成失败'));
        if (item.event === 'evidence') {
            setEvidences((value) => [...value, { ...data, access_status: 'ACTIVE' }]);
        }
        if (['proposal_created', 'proposal_updated', 'proposal_validation'].includes(item.event)) {
            void query.invalidateQueries({
                queryKey: ['tenant', tenantId, 'action-proposals', selectedRef.current],
            });
        }
    };
    const send = async (retryText, retryOfMessageId, extras) => {
        const text = (retryText ?? input).trim();
        if (!text || running || sendInFlightRef.current)
            return;
        const guard = requestId();
        const retrying = retryOfMessageId != null && retryOfMessageId > 0;
        const user = pendingUserMessage(text, guard);
        const fromIndex = selected != null ? (detail.data?.messages.length ?? 0) : 0;
        useCopilotStore.getState().controller?.abort();
        const abort = new AbortController();
        autoScroll.current = true;
        runRef.current = guard;
        sendInFlightRef.current = true;
        liveMessageIdRef.current = null;
        seenSeqRef.current = new Set();
        terminalRef.current = false;
        lastProgressRef.current = Date.now();
        setConnection('CONNECTING');
        setCancelRequested(false);
        queueRef.current?.close();
        const queue = createStreamFrameQueue({
            onEvent: (event) => handleEvent(event, guard),
        });
        queueRef.current = queue;
        setController(abort);
        setLastMessage(text);
        setInput('');
        setDraft('');
        setTools([]);
        setEvidences([]);
        setAnalysisStatus('');
        setAgentRun(null);
        setSkillRuns([]);
        setIntentStatus(null);
        setContextDebug(null);
        setError('');
        setPendingUser(retrying ? null : user);
        setRetryTarget(retrying ? retryOfMessageId : null);
        setPendingFromIndex(fromIndex);
        setPendingConversationId(selected);
        setRunning(true);
        let conversationId = selected;
        try {
            if (conversationId == null) {
                const created = await create.mutateAsync();
                conversationId = created.id;
                if (runRef.current !== guard)
                    return;
                setPendingConversationId(conversationId);
            }
            const key = ['tenant', tenantId, 'copilot-conversation', conversationId];
            if (!retrying) {
                query.setQueryData(key, (old) => seedConversationWithUser(old, conversationId, user, old?.title));
            }
            if (abort.signal.aborted) {
                setPendingUser(null);
                setPendingConversationId(null);
                return;
            }
            await streamChat({
                conversationId,
                message: text,
                clientRequestId: guard,
                signal: abort.signal,
                onEvent: (event) => {
                    queue.push(event);
                },
                skillMode,
                skillKey,
                retryOfMessageId: retrying ? retryOfMessageId : undefined,
                businessTaskId: retrying ? undefined : extras?.businessTaskId ?? explicitTaskId,
                taskAction: retrying ? undefined : extras?.taskAction ?? taskAction,
                expectedTaskVersion: retrying ? undefined : activeTask?.version,
            });
            setTaskAction(undefined);
            setExplicitTaskId(undefined);
        }
        catch (cause) {
            if (!abort.signal.aborted)
                setError(cause instanceof Error ? cause.message : '生成失败');
            if (conversationId == null) {
                setPendingUser(null);
                setPendingConversationId(null);
                setInput(text);
            }
        }
        finally {
            if (abort.signal.aborted) {
                queue.close();
            }
            else {
                queue.flush();
                queue.close();
            }
            if (queueRef.current === queue)
                queueRef.current = null;
            sendInFlightRef.current = false;
            if (runRef.current === guard) {
                setRunning(false);
                setRetryTarget(null);
                setController(null);
                if (!terminalRef.current) {
                    setConnection('DISCONNECTED');
                    if (conversationId != null) {
                        const liveId = liveMessageIdRef.current;
                        if (liveId != null && liveId > 0) {
                            resetReconnectBudget(reconnectBudgetKey(conversationId, liveId));
                        }
                        setReconnectGeneration((value) => value + 1);
                    }
                }
                if (conversationId != null) {
                    void query.invalidateQueries({ queryKey: ['tenant', tenantId, 'copilot-conversation', conversationId] });
                    void query.invalidateQueries({ queryKey: ['tenant', tenantId, 'copilot-conversations'] });
                }
            }
        }
    };
    const empty = visible.length === 0 && !running && pendingForThisChat == null;
    const showSkeleton = selected != null && detail.isPending && pendingForThisChat == null && !running;
    return (_jsxs("div", { className: "relative flex h-full min-h-0 flex-col", children: [selected && detail.data?.title && visible.length > 0 ? (_jsxs("header", { className: "flex h-12 shrink-0 items-center justify-center gap-3 border-b border-[color:var(--nv-border)] bg-[var(--nv-bg-container)] px-16 text-sm font-medium text-[color:var(--nv-text-primary)]", children: [_jsx("span", { className: "truncate", children: detail.data.title }), activeTask ? (_jsxs("span", { className: "max-w-[40%] truncate rounded-[var(--nv-radius-control)] bg-[var(--nv-bg-selected)] px-2 py-0.5 text-[11px] font-normal text-[color:var(--nv-text-secondary)]", children: [activeTask.status === 'WAITING_INPUT' ? '等待补充' : '当前任务', " \u00B7 ", activeTask.goal.slice(0, 24) || activeTask.task_type] })) : null, (detail.data.tasks ?? []).length > 1 ? (_jsx("select", { className: "max-w-[180px] rounded-[var(--nv-radius-control)] border border-[color:var(--nv-border)] bg-transparent px-2 py-1 text-[11px] font-normal", value: activeTask?.id ?? '', onChange: (event) => {
                            const taskId = Number(event.target.value);
                            if (!selected || !taskId)
                                return;
                            void focusConversationTask(selected, taskId).then((task) => {
                                setActiveTask(task);
                                void query.invalidateQueries({ queryKey: ['tenant', tenantId, 'copilot-conversation', selected] });
                            });
                        }, children: (detail.data.tasks ?? []).map((task) => (_jsxs("option", { value: task.id, children: [task.status, " \u00B7 ", task.goal.slice(0, 20) || task.task_type] }, task.id))) })) : null, activeTask && (activeTask.status === 'WAITING_INPUT' || activeTask.status === 'ACTIVE') ? (_jsx("button", { type: "button", className: "text-[11px] font-normal text-[color:var(--nv-error)] hover:underline", onClick: () => {
                            if (!selected)
                                return;
                            void cancelConversationTask(selected, activeTask.id, activeTask.version).then((task) => {
                                setActiveTask(task.status === 'CANCELLED' ? null : task);
                                void query.invalidateQueries({ queryKey: ['tenant', tenantId, 'copilot-conversation', selected] });
                            });
                        }, children: "\u5173\u95ED\u4EFB\u52A1" })) : null] })) : null, activeTask?.status === 'WAITING_INPUT' ? (_jsx("div", { className: "shrink-0 border-b border-[color:var(--nv-border)] px-4 py-2 text-center text-xs text-[color:var(--nv-text-secondary)]", children: "\u7B49\u5F85\u8865\u5145\u53C2\u6570\u3002\u53EF\u53D1\u9001\u300C\u53D6\u6D88\u300D\u7ED3\u675F\u5F53\u524D\u4EFB\u52A1\uFF0C\u6216\u53D1\u9001\u300C\u91CD\u65B0\u5F00\u59CB\uFF1A\u65B0\u95EE\u9898\u300D\u3002" })) : null, _jsx("section", { ref: scroller, onScroll: (event) => {
                    const el = event.currentTarget;
                    autoScroll.current = el.scrollHeight - el.scrollTop - el.clientHeight < 80;
                }, className: "copilot-scroll min-h-0 flex-1 overflow-auto px-4 pb-4 pt-6", children: empty ? (_jsx(ChatEmptyState, { disabled: running || create.isPending, onPrompt: (text) => void send(text) })) : showSkeleton ? (_jsx("div", { className: "mx-auto max-w-[var(--nv-chat-max-width)] pt-10", children: _jsx(Skeleton, { active: true, paragraph: { rows: 8 } }) })) : (_jsxs("div", { className: "mx-auto flex max-w-[var(--nv-chat-max-width)] flex-col gap-6", children: [visible.map((message, index) => (_jsx(ChatMessage, { conversationId: selected, message: cancelRequested && message.status === 'RUNNING'
                                ? { ...message, interrupt_reason: message.interrupt_reason ?? 'cancel_requested' }
                                : message, onCancelIntent: message.id < 0 && intentStatus?.pending ? () => void send('取消', undefined, { taskAction: 'cancel' }) : undefined, onSelectTask: (task) => void send(lastMessage || '继续这个任务', undefined, { businessTaskId: task.id, taskAction: 'continue' }), onStartNewTask: () => void send(lastMessage, undefined, { taskAction: 'new' }), onRetry: canRetryMessage(message)
                                ? () => {
                                    const prior = originalUserForRetry(visible, message);
                                    if (prior?.role === 'user')
                                        void send(prior.content, message.id);
                                }
                                : undefined, onReconnect: selected != null && message.id > 0
                                ? () => {
                                    resetReconnectBudget(reconnectBudgetKey(selected, message.id));
                                    setReconnectAttempt(0);
                                    setConnection('CONNECTING');
                                    setReconnectGeneration((value) => value + 1);
                                }
                                : undefined, onCancelRun: selected != null && message.id > 0
                                ? () => {
                                    setCancelRequested(true);
                                    void cancelChatRun(selected, message.id)
                                        .catch(() => undefined)
                                        .finally(() => {
                                        void query.invalidateQueries({
                                            queryKey: ['tenant', tenantId, 'copilot-conversation', selected],
                                        });
                                    });
                                }
                                : undefined, onViewRun: hasRunnableDetails(message)
                                ? () => {
                                    document.getElementById(`copilot-run-detail-${message.id}`)?.scrollIntoView({
                                        behavior: 'smooth',
                                        block: 'start',
                                    });
                                }
                                : undefined }, visibleMessageKey(message, index)))), (proposals.data?.items ?? []).map((proposal) => (_jsx(ProposalCard, { value: proposal, onChanged: () => void query.invalidateQueries({ queryKey: ['tenant', tenantId, 'action-proposals', selected] }) }, proposal.id))), _jsx("div", { ref: bottom })] })) }), error ? (_jsxs("div", { className: "copilot-error mx-auto flex w-full max-w-[var(--nv-chat-max-width)] shrink-0 items-start gap-3 rounded-[var(--nv-radius-card)] border border-[color:var(--nv-error)] bg-[var(--nv-bg-container)] px-4 py-3 text-sm text-[color:var(--nv-error)] ", children: [_jsx(AlertCircle, { size: 16, className: "mt-0.5 shrink-0" }), _jsx("div", { className: "min-w-0 flex-1", children: error }), _jsxs("button", { type: "button", disabled: !lastMessage || running, onClick: () => void send(lastMessage), className: "inline-flex items-center gap-1 rounded-[var(--nv-radius-control)] px-2 py-1 text-xs font-medium text-[color:var(--nv-primary)] hover:bg-[var(--nv-bg-selected)] disabled:opacity-40", children: [_jsx(RotateCcw, { size: 12 }), "\u91CD\u8BD5"] }), _jsx("button", { type: "button", onClick: () => setError(''), className: "text-[color:var(--nv-text-disabled)]", "aria-label": "\u5173\u95ED\u9519\u8BEF", children: _jsx(X, { size: 14 }) })] })) : null, _jsx(ChatComposer, { value: input, running: running, disabled: create.isPending, placeholder: selected ? '询问 ERP 数据，或指定知识库 ID 查询制度与流程' : '先提问，或选择一个快捷问题开始', onChange: setInput, onSend: () => void send(), onStop: () => {
                    setCancelRequested(true);
                    const conversationId = selected ?? pendingConversationId;
                    const messageId = liveMessageIdRef.current;
                    if (conversationId != null && messageId != null && messageId > 0) {
                        void cancelChatRun(conversationId, messageId).catch(() => undefined);
                    }
                    queueRef.current?.close();
                    controller?.abort();
                }, skillMode: skillMode, skillKey: skillKey, skills: skillCatalog.data?.items ?? [], autoAvailable: Boolean(skillCatalog.data?.auto_available), onSkillModeChange: (mode) => {
                    setSkillMode(mode);
                    if (mode === 'MANUAL' && !skillKey)
                        setSkillKey(skillCatalog.data?.items[0]?.skill_key);
                }, onSkillKeyChange: setSkillKey })] }));
}
