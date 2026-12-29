import { jsx as _jsx, jsxs as _jsxs } from "react/jsx-runtime";
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Alert, Button, Card, Descriptions, Empty, Form, Input, Modal, Progress, Select, Space, Table, Tabs, Tag, Tree } from 'antd';
import { useState } from 'react';
import { createEvaluationDataset, createEvaluationCase, createEvaluationRun, createEvaluationComparison, freezeEvaluationDataset, getAgentTrace, getEvaluationRun, getEvaluationDataset, importV8EvaluationCases, importV9EvaluationCases, importV14SkillCases, importV15IntentCases, importV24RegressionCases, createCaseFromRun, runReleaseGate, listEvaluationDatasets, listEvaluationRuns, listEvaluationVersions, getSkillEvaluationDiagnostics, getSkillEvaluationReport, pauseEvaluationRun, resumeEvaluationRun, cancelEvaluationRun, } from '@/api/evaluations';
import { useCopilotStore } from '@/store';
function DatasetPanel() {
    const tenantId = useCopilotStore((state) => state.tenantId);
    const client = useQueryClient();
    const [open, setOpen] = useState(false);
    const [selectedDataset, setSelectedDataset] = useState();
    const [caseOpen, setCaseOpen] = useState(false);
    const [fromRunOpen, setFromRunOpen] = useState(false);
    const [form] = Form.useForm();
    const [caseForm] = Form.useForm();
    const [fromRunForm] = Form.useForm();
    const datasets = useQuery({
        queryKey: ['tenant', tenantId, 'agent-evaluation-datasets'],
        queryFn: ({ signal }) => listEvaluationDatasets(signal),
        enabled: tenantId != null,
    });
    const create = useMutation({
        mutationFn: createEvaluationDataset,
        onSuccess: () => {
            setOpen(false);
            form.resetFields();
            void client.invalidateQueries({ queryKey: ['tenant', tenantId, 'agent-evaluation-datasets'] });
        },
    });
    const detail = useQuery({ queryKey: ['tenant', tenantId, 'agent-evaluation-dataset', selectedDataset], queryFn: ({ signal }) => getEvaluationDataset(selectedDataset, signal), enabled: selectedDataset != null });
    const createCase = useMutation({
        mutationFn: (values) => createEvaluationCase(selectedDataset, values),
        onSuccess: () => {
            setCaseOpen(false);
            caseForm.resetFields();
            void client.invalidateQueries({ queryKey: ['tenant', tenantId, 'agent-evaluation-dataset', selectedDataset] });
        },
    });
    const importV8 = useMutation({
        mutationFn: importV8EvaluationCases,
        onSuccess: () => void client.invalidateQueries({ queryKey: ['tenant', tenantId, 'agent-evaluation-dataset', selectedDataset] }),
    });
    const importV9 = useMutation({
        mutationFn: importV9EvaluationCases,
        onSuccess: () => void client.invalidateQueries({ queryKey: ['tenant', tenantId, 'agent-evaluation-dataset', selectedDataset] }),
    });
    const importV14 = useMutation({
        mutationFn: importV14SkillCases,
        onSuccess: () => void client.invalidateQueries({ queryKey: ['tenant', tenantId, 'agent-evaluation-dataset', selectedDataset] }),
    });
    const importV15 = useMutation({
        mutationFn: importV15IntentCases,
        onSuccess: () => void client.invalidateQueries({ queryKey: ['tenant', tenantId, 'agent-evaluation-dataset', selectedDataset] }),
    });
    const importV24 = useMutation({
        mutationFn: importV24RegressionCases,
        onSuccess: () => void client.invalidateQueries({ queryKey: ['tenant', tenantId, 'agent-evaluation-dataset', selectedDataset] }),
    });
    const fromRun = useMutation({
        mutationFn: (values) => createCaseFromRun(selectedDataset, {
            agent_run_id: Number(values.agent_run_id),
            external_key: values.external_key,
        }),
        onSuccess: () => {
            setFromRunOpen(false);
            fromRunForm.resetFields();
            void client.invalidateQueries({ queryKey: ['tenant', tenantId, 'agent-evaluation-dataset', selectedDataset] });
        },
    });
    const freeze = useMutation({
        mutationFn: freezeEvaluationDataset,
        onSuccess: () => void client.invalidateQueries({ queryKey: ['tenant', tenantId, 'agent-evaluation-datasets'] }),
    });
    const rows = datasets.data?.items ?? [];
    return (_jsxs(Card, { title: "\u8BC4\u6D4B\u6570\u636E\u96C6", extra: _jsx(Button, { type: "primary", onClick: () => setOpen(true), children: "\u521B\u5EFA\u6570\u636E\u96C6" }), children: [rows.length ? (_jsx(Table, { size: "middle", scroll: { x: 1400 }, rowKey: "id", pagination: false, dataSource: rows, columns: [
                    { title: '名称', dataIndex: 'name' },
                    { title: '状态', dataIndex: 'status', render: (value) => _jsx(Tag, { children: value }) },
                    { title: '冻结版本', dataIndex: 'current_version' },
                    {
                        title: '操作',
                        render: (_, row) => _jsxs(Space, { children: [_jsx(Button, { size: "small", onClick: () => setSelectedDataset(row.id), children: "\u67E5\u770B Case" }), _jsx(Button, { size: "small", loading: importV8.isPending, onClick: () => { setSelectedDataset(row.id); importV8.mutate(row.id); }, children: "\u5BFC\u5165 V8 30\u9898" }), _jsx(Button, { size: "small", loading: importV9.isPending, onClick: () => { setSelectedDataset(row.id); importV9.mutate(row.id); }, children: "\u5BFC\u5165 V9 100\u9898" }), _jsx(Button, { size: "small", loading: importV14.isPending, onClick: () => { setSelectedDataset(row.id); importV14.mutate(row.id); }, children: "\u5BFC\u5165 V14.3 Skill 120\u9898" }), _jsx(Button, { size: "small", loading: importV15.isPending, onClick: () => { setSelectedDataset(row.id); importV15.mutate(row.id); }, children: "\u5BFC\u5165 V15 Intent 125\u9898" }), _jsx(Button, { size: "small", loading: importV24.isPending, onClick: () => { setSelectedDataset(row.id); importV24.mutate(row.id); }, children: "\u5BFC\u5165 V24 \u56DE\u5F52\u7528\u4F8B" }), _jsx(Button, { size: "small", loading: freeze.isPending, onClick: () => freeze.mutate(row.id), children: "\u51BB\u7ED3\u65B0\u7248\u672C" })] }),
                    },
                ] })) : _jsx(Empty, { description: "\u5C1A\u65E0\u8BC4\u6D4B\u6570\u636E\u96C6" }), _jsx(Modal, { title: "\u521B\u5EFA\u8BC4\u6D4B\u6570\u636E\u96C6", open: open, onCancel: () => setOpen(false), onOk: () => form.validateFields().then((values) => create.mutate(values)), confirmLoading: create.isPending, children: _jsxs(Form, { form: form, layout: "vertical", children: [_jsx(Form.Item, { name: "name", label: "\u540D\u79F0", rules: [{ required: true }], children: _jsx(Input, {}) }), _jsx(Form.Item, { name: "description", label: "\u8BF4\u660E", children: _jsx(Input.TextArea, {}) })] }) }), _jsxs(Modal, { width: 980, title: "\u8BC4\u6D4B Case", open: selectedDataset != null, onCancel: () => setSelectedDataset(undefined), footer: null, children: [_jsxs(Space, { className: "mb-3", children: [_jsx(Button, { type: "primary", onClick: () => setCaseOpen(true), children: "\u65B0\u589E Case" }), _jsx(Button, { onClick: () => setFromRunOpen(true), children: "\u4ECE\u5386\u53F2 Run \u751F\u6210\u8349\u7A3F" })] }), _jsx(Table, { rowKey: "id", size: "small", pagination: { pageSize: 10 }, dataSource: detail.data?.cases ?? [], columns: [
                            { title: 'Key', dataIndex: 'external_key' },
                            { title: '分类', dataIndex: 'case_type' },
                            { title: '问题', dataIndex: 'user_input', ellipsis: true },
                            { title: '审核', dataIndex: 'status', render: (value) => _jsx(Tag, { children: value }) },
                        ], expandable: { expandedRowRender: (row) => _jsx("pre", { className: "max-h-64 overflow-auto text-xs", children: JSON.stringify({ expected_behavior: row.expected_behavior, expected_tools: row.expected_tools, expected_arguments: row.expected_arguments, expected_evidence: row.expected_evidence, forbidden_actions: row.forbidden_actions }, null, 2) }) } })] }), _jsxs(Modal, { title: "\u4ECE\u5386\u53F2 Run \u751F\u6210\u8BC4\u6D4B\u8349\u7A3F", open: fromRunOpen, onCancel: () => setFromRunOpen(false), onOk: () => fromRunForm.validateFields().then((values) => fromRun.mutate(values)), confirmLoading: fromRun.isPending, children: [_jsx(Alert, { className: "mb-3", type: "info", showIcon: true, message: "\u751F\u6210\u7ED3\u679C\u9ED8\u8BA4\u4E3A NEEDS_REVIEW\uFF0C\u4E0D\u4F1A\u590D\u5236 Token \u6216\u5B8C\u6574\u4E1A\u52A1\u6B63\u6587\u3002" }), _jsxs(Form, { form: fromRunForm, layout: "vertical", children: [_jsx(Form.Item, { name: "agent_run_id", label: "\u672C\u79DF\u6237 AgentRun ID", rules: [{ required: true }], children: _jsx(Input, { type: "number" }) }), _jsx(Form.Item, { name: "external_key", label: "\u7A33\u5B9A Key\uFF08\u53EF\u9009\uFF09", children: _jsx(Input, {}) })] })] }), _jsx(Modal, { title: "\u65B0\u589E\u7ED3\u6784\u5316 Case", open: caseOpen, onCancel: () => setCaseOpen(false), onOk: () => caseForm.validateFields().then((values) => createCase.mutate(values)), confirmLoading: createCase.isPending, children: _jsxs(Form, { form: caseForm, layout: "vertical", initialValues: { status: 'NEEDS_REVIEW' }, children: [_jsx(Form.Item, { name: "external_key", label: "\u7A33\u5B9A Key", rules: [{ required: true }], children: _jsx(Input, {}) }), _jsx(Form.Item, { name: "case_type", label: "\u5206\u7C7B", rules: [{ required: true }], children: _jsx(Input, {}) }), _jsx(Form.Item, { name: "user_input", label: "\u7528\u6237\u95EE\u9898", rules: [{ required: true }], children: _jsx(Input.TextArea, { rows: 4 }) }), _jsx(Form.Item, { name: "status", label: "\u5BA1\u6838\u72B6\u6001", children: _jsx(Select, { options: ['NEEDS_REVIEW', 'READY', 'DISABLED'].map((value) => ({ label: value, value })) }) })] }) })] }));
}
function RunPanel() {
    const tenantId = useCopilotStore((state) => state.tenantId);
    const client = useQueryClient();
    const datasets = useQuery({ queryKey: ['tenant', tenantId, 'agent-evaluation-datasets'], queryFn: ({ signal }) => listEvaluationDatasets(signal), enabled: tenantId != null });
    const runs = useQuery({ queryKey: ['tenant', tenantId, 'agent-evaluation-runs'], queryFn: ({ signal }) => listEvaluationRuns(signal), enabled: tenantId != null, refetchInterval: 3000 });
    const [datasetId, setDatasetId] = useState();
    const versions = useQuery({ queryKey: ['tenant', tenantId, 'agent-evaluation-versions', datasetId], queryFn: ({ signal }) => listEvaluationVersions(datasetId, signal), enabled: datasetId != null });
    const [versionId, setVersionId] = useState();
    const [mode, setMode] = useState('AUTO');
    const [executionKind, setExecutionKind] = useState('REPLAY');
    const [selectorProfile, setSelectorProfile] = useState('HYBRID');
    const [selectedRun, setSelectedRun] = useState();
    const detail = useQuery({ queryKey: ['tenant', tenantId, 'agent-evaluation-run', selectedRun], queryFn: ({ signal }) => getEvaluationRun(selectedRun, signal), enabled: selectedRun != null });
    const create = useMutation({
        mutationFn: () => createEvaluationRun({ dataset_version_id: versionId, mode, execution_kind: executionKind, idempotency_key: crypto.randomUUID(), config: { selector_profile: selectorProfile, skill_enabled: selectorProfile !== 'BASELINE', intent_use_llm: executionKind === 'INTENT_LIVE' } }),
        onSuccess: () => void client.invalidateQueries({ queryKey: ['tenant', tenantId, 'agent-evaluation-runs'] }),
    });
    const updateRun = useMutation({
        mutationFn: ({ action, id }) => action === 'pause' ? pauseEvaluationRun(id) : action === 'resume' ? resumeEvaluationRun(id) : cancelEvaluationRun(id),
        onSuccess: () => void client.invalidateQueries({ queryKey: ['tenant', tenantId, 'agent-evaluation-runs'] }),
    });
    const rows = runs.data?.items ?? [];
    return (_jsxs(Space, { direction: "vertical", size: 16, className: "w-full", children: [_jsxs(Card, { title: "\u542F\u52A8\u5B89\u5168\u8BC4\u6D4B", children: [_jsxs(Space, { wrap: true, children: [_jsx(Select, { className: "w-64", placeholder: "\u9009\u62E9\u6570\u636E\u96C6", options: (datasets.data?.items ?? []).filter((item) => item.current_version > 0).map((item) => ({ label: item.name, value: item.id })), onChange: (value) => { setDatasetId(value); setVersionId(undefined); } }), _jsx(Select, { className: "w-48", placeholder: "\u9009\u62E9\u51BB\u7ED3\u7248\u672C", value: versionId, options: (versions.data ?? []).map((item) => ({ label: `v${item.version} · ${item.ready_count}/${item.case_count} READY`, value: item.id })), onChange: setVersionId }), _jsx(Select, { value: mode, options: ['SINGLE', 'MULTI', 'AUTO'].map((value) => ({ label: value, value })), onChange: setMode }), _jsx(Select, { value: executionKind, className: "w-56", options: [
                                    { label: '确定性 Replay（不重跑 Agent）', value: 'REPLAY' },
                                    { label: 'LIVE 真实执行', value: 'LIVE' },
                                    { label: 'Selector Live', value: 'SELECTOR_LIVE' },
                                    { label: 'Intent Live', value: 'INTENT_LIVE' },
                                    { label: 'E2E 完整链路', value: 'END_TO_END' },
                                ], onChange: setExecutionKind }), _jsx(Select, { value: selectorProfile, className: "w-40", options: ['BASELINE', 'BASIC', 'HYBRID'].map((value) => ({ label: value, value })), onChange: setSelectorProfile }), _jsxs(Button, { type: "primary", disabled: !versionId, loading: create.isPending, onClick: () => create.mutate(), children: ["\u542F\u52A8 ", executionKind, " Run"] })] }), _jsx("div", { className: "mt-3 text-xs text-slate-500", children: "REPLAY \u53EA\u91CD\u8BC4\u5386\u53F2\u8BC1\u636E\uFF0C\u4E0D\u91CD\u8DD1 Agent\u3002LIVE/E2E \u8D70 PersistentChat + Harness\uFF0C\u9ED8\u8BA4\u7981\u6B62\u5199\u5DE5\u5177\uFF0C\u8BC4\u6D4B\u8EAB\u4EFD\u4E0D\u662F\u7BA1\u7406\u5458\u3002MOCK \u6210\u529F\u4E0D\u80FD\u5F53\u6210\u751F\u4EA7\u80FD\u529B\u62A5\u544A\u3002" })] }), _jsx(Card, { title: "\u8FD0\u884C\u8BB0\u5F55", children: rows.length ? (_jsx(Table, { rowKey: "id", pagination: false, dataSource: rows, columns: [
                        { title: 'Run', dataIndex: 'id', render: (value) => `#${value}` },
                        { title: '模式', dataIndex: 'mode' },
                        { title: '类型', dataIndex: 'execution_kind' },
                        { title: '状态', dataIndex: 'status', render: (value) => _jsx(Tag, { children: value }) },
                        {
                            title: '进度',
                            render: (_, row) => _jsx(Progress, { percent: row.total_cases ? Math.round((row.completed_cases / row.total_cases) * 100) : 0, size: "small" }),
                        },
                        { title: '失败', dataIndex: 'failed_cases' },
                        { title: '操作', render: (_, row) => _jsxs(Space, { children: [_jsx(Button, { size: "small", onClick: () => setSelectedRun(row.id), children: "Case \u4E0E\u6307\u6807" }), row.status === 'RUNNING' || row.status === 'QUEUED' ? _jsx(Button, { size: "small", onClick: () => updateRun.mutate({ action: 'pause', id: row.id }), children: "\u6682\u505C" }) : null, row.status === 'PAUSED' ? _jsx(Button, { size: "small", onClick: () => updateRun.mutate({ action: 'resume', id: row.id }), children: "\u7EE7\u7EED" }) : null, ['QUEUED', 'RUNNING', 'PAUSED'].includes(row.status) ? _jsx(Button, { size: "small", danger: true, onClick: () => updateRun.mutate({ action: 'cancel', id: row.id }), children: "\u7EC8\u6B62\u540E\u7EED Case" }) : null] }) },
                    ] })) : _jsx(Empty, { description: "\u5C1A\u65E0\u8BC4\u6D4B\u8FD0\u884C\uFF1B\u4E0D\u4F1A\u663E\u793A\u865A\u6784\u6307\u6807" }) }), _jsx(Modal, { width: 960, title: `评测 Run #${selectedRun ?? ''}`, open: selectedRun != null, onCancel: () => setSelectedRun(undefined), footer: null, children: detail.data ? _jsx(RunDetail, { detail: detail.data }) : _jsx("div", { children: "\u52A0\u8F7D\u4E2D\u2026" }) })] }));
}
function RunDetail({ detail }) {
    const metrics = detail.metrics ?? {};
    return (_jsxs(Space, { direction: "vertical", className: "w-full", children: [_jsx(Descriptions, { size: "small", bordered: true, column: 3, items: [
                    { key: 'status', label: '状态', children: detail.status },
                    { key: 'mode', label: '模式', children: detail.mode },
                    { key: 'progress', label: '进度', children: `${detail.completed_cases}/${detail.total_cases}` },
                ] }), Object.keys(metrics).length ? _jsx("pre", { className: "nv-code", children: JSON.stringify(metrics, null, 2) }) : _jsx(Empty, { description: "\u5C1A\u65E0\u805A\u5408\u6307\u6807" }), _jsx(Table, { rowKey: "id", size: "small", pagination: { pageSize: 10 }, dataSource: detail.cases, columns: [
                    { title: 'Case', dataIndex: 'case_key' },
                    { title: '执行', dataIndex: 'status', render: (value) => _jsx(Tag, { children: value }) },
                    { title: '任务结果', dataIndex: 'task_outcome' },
                    { title: '错误码', dataIndex: 'error_code', render: (value) => value ?? '-' },
                ], expandable: { expandedRowRender: (row) => _jsx("pre", { className: "overflow-auto text-xs", children: JSON.stringify({ answer: row.actual_answer, metrics: row.metrics, assertions: row.assertion_results }, null, 2) }) } }), _jsx(SkillDiagnostics, { runId: detail.id })] }));
}
function SkillDiagnostics({ runId }) {
    const query = useQuery({ queryKey: ['skill-evaluation-diagnostics', runId], queryFn: ({ signal }) => getSkillEvaluationDiagnostics(runId, signal) });
    const report = useQuery({ queryKey: ['skill-evaluation-report', runId], queryFn: ({ signal }) => getSkillEvaluationReport(runId, signal) });
    const traces = (report.data?.cases ?? []).filter((item) => item.selection_trace);
    if (!query.data?.failures.length && !traces.length)
        return _jsx(Alert, { type: "success", showIcon: true, message: "\u6CA1\u6709\u786E\u5B9A\u6027 Skill \u5931\u8D25\u5206\u7C7B" });
    return _jsxs(Card, { size: "small", title: "Skill \u5931\u8D25\u8BCA\u65AD\u3001\u9009\u62E9\u8DEF\u5F84\u4E0E\u4EBA\u5DE5\u4F18\u5316\u5EFA\u8BAE", children: [query.data?.failures.length ? (_jsx(Table, { rowKey: "category", size: "small", pagination: false, dataSource: query.data.failures, columns: [
                    { title: '阶段', dataIndex: 'category' },
                    { title: '数量', dataIndex: 'count' },
                    { title: '建议', dataIndex: 'suggestion' },
                    { title: 'Case', dataIndex: 'case_keys', render: (value) => value.slice(0, 5).join(', ') },
                ] })) : _jsx(Alert, { type: "success", showIcon: true, message: "\u6CA1\u6709\u786E\u5B9A\u6027 Skill \u5931\u8D25\u5206\u7C7B" }), traces.length ? _jsx(Table, { className: "mt-3", rowKey: "case_key", size: "small", pagination: { pageSize: 5 }, dataSource: traces, columns: [
                    { title: 'Case', dataIndex: 'case_key' },
                    { title: '结果', dataIndex: 'task_outcome' },
                    { title: 'Selection Trace', dataIndex: 'selection_trace', render: (value) => _jsx("pre", { className: "max-w-xl overflow-auto text-xs", children: JSON.stringify(value, null, 2) }) },
                ] }) : null] });
}
function ComparisonPanel() {
    const tenantId = useCopilotStore((state) => state.tenantId);
    const runs = useQuery({ queryKey: ['tenant', tenantId, 'agent-evaluation-runs'], queryFn: ({ signal }) => listEvaluationRuns(signal), enabled: tenantId != null });
    const [baseline, setBaseline] = useState();
    const [candidate, setCandidate] = useState();
    const compare = useMutation({ mutationFn: () => createEvaluationComparison(baseline, candidate) });
    const gate = useMutation({ mutationFn: () => runReleaseGate({ baseline_run_id: baseline, candidate_run_id: candidate }) });
    const options = (runs.data?.items ?? []).map((run) => ({ label: `#${run.id} ${run.mode} ${run.status}`, value: run.id }));
    const result = compare.data;
    return _jsxs(Card, { title: "Baseline / Candidate \u56DE\u5F52\u5BF9\u6BD4", children: [_jsxs(Space, { wrap: true, children: [_jsx(Select, { className: "w-56", placeholder: "Baseline Run", options: options, onChange: setBaseline }), _jsx(Select, { className: "w-56", placeholder: "Candidate Run", options: options, onChange: setCandidate }), _jsx(Button, { type: "primary", disabled: !baseline || !candidate || baseline === candidate, loading: compare.isPending, onClick: () => compare.mutate(), children: "\u751F\u6210\u914D\u5BF9\u62A5\u544A" }), _jsx(Button, { disabled: !candidate, loading: gate.isPending, onClick: () => gate.mutate(), children: "\u53D1\u5E03\u95E8\u7981" })] }), gate.data ? _jsx(Alert, { className: "mt-3", type: gate.data.status === 'PASS' ? 'success' : gate.data.status === 'FAIL' ? 'error' : 'warning', showIcon: true, message: `门禁 ${gate.data.status}`, description: gate.data.reason }) : null, result ? _jsxs("div", { className: "mt-4", children: [result.comparable ? _jsx(Alert, { type: "success", showIcon: true, message: "\u51BB\u7ED3\u7248\u672C\u4E0E\u73AF\u5883\u4E25\u683C\u53EF\u6BD4" }) : _jsx(Alert, { type: "warning", showIcon: true, message: "\u975E\u4E25\u683C\u53EF\u6BD4", description: result.incomparable_reason }), _jsx("pre", { className: "nv-code", children: JSON.stringify(result.report, null, 2) })] }) : _jsx(Empty, { className: "mt-8", description: "\u9009\u62E9\u4E24\u4E2A\u5DF2\u5B8C\u6210 Run \u67E5\u770B\u771F\u5B9E\u5DEE\u5F02" })] });
}
function TracePanel() {
    const tenantId = useCopilotStore((state) => state.tenantId);
    const [input, setInput] = useState('');
    const [runId, setRunId] = useState();
    const trace = useQuery({ queryKey: ['tenant', tenantId, 'agent-trace', runId], queryFn: ({ signal }) => getAgentTrace(runId, signal), enabled: runId != null });
    const data = trace.data;
    const tree = data ? [{ title: `AgentRun #${String(data.agent_run?.id ?? '')}`, key: 'run', children: (data.tasks ?? []).map((task, index) => ({ title: `${String(task.agent_name)} · ${String(task.status)}`, key: `task-${index}`, children: [
                    ...(data.model_calls ?? []).filter((item) => item.agent_task_id === task.task_id).map((item, callIndex) => ({ title: `ModelCall ${String(item.status)} · ${String(item.duration_ms ?? '-')} ms`, key: `model-${index}-${callIndex}` })),
                    ...(data.tool_runs ?? []).filter((item) => item.agent_task_id === task.task_id).map((item, toolIndex) => ({ title: `Tool ${String(item.tool_name)} · ${String(item.status)}`, key: `tool-${index}-${toolIndex}` })),
                    ...(data.evidences ?? []).filter((item) => item.agent_task_id === task.task_id).map((item, evidenceIndex) => ({ title: `Evidence ${String(item.citation_id)} · ${String(item.source_type)}`, key: `evidence-${index}-${evidenceIndex}` })),
                ] })) }] : [];
    return _jsxs(Card, { title: "Agent Trace Viewer", children: [_jsxs(Space, { children: [_jsx(Input, { value: input, onChange: (event) => setInput(event.target.value), placeholder: "AgentRun ID" }), _jsx(Button, { type: "primary", onClick: () => setRunId(Number(input)), disabled: !Number(input), children: "\u52A0\u8F7D Trace" })] }), data?.correlation ? _jsx("pre", { className: "nv-code-plain", children: JSON.stringify(data.correlation, null, 2) }) : null, tree.length ? _jsx(Tree, { className: "mt-4", defaultExpandAll: true, treeData: tree }) : _jsx(Empty, { className: "mt-8", description: "\u8F93\u5165\u53EF\u8BBF\u95EE\u7684 AgentRun ID" }), data?.spans?.length ? _jsx("pre", { className: "nv-code", children: JSON.stringify(data.spans, null, 2) }) : null] });
}
export default function EvaluationCenterPage() {
    return (_jsxs("section", { className: "nv-page", children: [_jsx("header", { className: "nv-page-header", children: _jsxs("div", { children: [_jsx("h1", { children: "Agent Evaluation Center" }), _jsx("p", { children: "\u51BB\u7ED3\u6570\u636E\u96C6\u3001\u5F02\u6B65 Run\u3001\u771F\u5B9E Trace\u3001\u610F\u56FE\u8BC6\u522B\u6307\u6807\u4E0E Single/Multi \u5BF9\u7167" })] }) }), _jsx(Tabs, { items: [
                    { key: 'datasets', label: '数据集', children: _jsx(DatasetPanel, {}) },
                    { key: 'runs', label: '运行与指标', children: _jsx(RunPanel, {}) },
                    { key: 'comparison', label: 'Single / Multi 对比', children: _jsx(ComparisonPanel, {}) },
                    { key: 'trace', label: 'Trace', children: _jsx(TracePanel, {}) },
                ] })] }));
}
