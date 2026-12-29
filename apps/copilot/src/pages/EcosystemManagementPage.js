import { jsx as _jsx, jsxs as _jsxs, Fragment as _Fragment } from "react/jsx-runtime";
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Alert, Button, Card, Descriptions, Drawer, Empty, Form, Input, InputNumber, message, Modal, Select, Space, Table, Tabs, Tag, Typography, Upload, } from 'antd';
import { useMemo, useState } from 'react';
import { createMcpServer, createSkill, createSkillVersion, diffSkillVersions, discoverMcpTools, getSkill, importSkillPackage, importSkillTemplates, listMcpServers, listMcpTools, listSkillRuns, listSkills, probeMcpServer, reviewMcpServer, reviewMcpTool, reviewSkill, rollbackSkill, runSkill, setMcpServerEnabled, setSkillDeprecated, setSkillEnabled, } from '@/api/ecosystem';
const { Paragraph, Text, Title } = Typography;
const json = (value) => JSON.stringify(value, null, 2);
function errorText(error) {
    return error instanceof Error ? error.message : '请求失败，请稍后重试';
}
function inputForSchema(schema) {
    if (schema.type === 'integer' || schema.type === 'number') {
        return _jsx(InputNumber, { className: "w-full", min: schema.minimum, max: schema.maximum });
    }
    if (schema.type === 'boolean') {
        return _jsx(Select, { options: [{ value: true, label: '是' }, { value: false, label: '否' }] });
    }
    if (schema.type === 'array' || schema.type === 'object') {
        return _jsx(Input.TextArea, { rows: 3, placeholder: schema.type === 'array' ? '[1, 2]' : '{"key":"value"}' });
    }
    return _jsx(Input, { placeholder: schema.format === 'date' ? 'YYYY-MM-DD' : schema.description });
}
function parseSchemaInput(schema, values) {
    const output = {};
    for (const [name, value] of Object.entries(values)) {
        const field = schema.properties?.[name];
        if (value === undefined || value === '')
            continue;
        if (field?.type === 'array' || field?.type === 'object') {
            output[name] = JSON.parse(String(value));
        }
        else
            output[name] = value;
    }
    return output;
}
export function RunDetail({ run }) {
    const evidence = run.output_snapshot.evidence ?? [];
    const toolCalls = run.output_snapshot.tool_calls ?? [];
    return (_jsxs(Space, { direction: "vertical", className: "w-full", size: "middle", children: [run.safe_error && _jsx(Alert, { type: "error", showIcon: true, message: run.safe_error }), _jsx(Descriptions, { size: "small", bordered: true, column: 2, items: [
                    { key: 'status', label: '状态', children: _jsx(Tag, { children: run.status }) },
                    { key: 'version', label: '版本', children: `v${run.skill_version}` },
                    { key: 'started', label: '开始', children: run.started_at ?? '-' },
                    { key: 'finished', label: '结束', children: run.finished_at ?? '-' },
                ] }), _jsxs("div", { className: "nv-stack", children: [_jsx(Text, { strong: true, children: "\u7ED3\u6784\u5316\u7ED3\u679C" }), _jsx("pre", { className: "nv-code", children: json(run.output_snapshot.result ?? {}) })] }), _jsxs("div", { className: "nv-stack", children: [_jsx(Text, { strong: true, children: "Tool \u6267\u884C\u6458\u8981" }), _jsx("pre", { className: "nv-code-plain", children: json(toolCalls) })] }), _jsxs("div", { className: "nv-stack", children: [_jsx(Text, { strong: true, children: "Evidence" }), _jsx("pre", { className: "nv-code-plain", children: json(evidence) })] })] }));
}
export default function EcosystemManagementPage({ canMcpRead, canMcpManage, canSkillRead, canSkillManage, canSkillRun, }) {
    const queryClient = useQueryClient();
    const [serverOpen, setServerOpen] = useState(false);
    const [skillOpen, setSkillOpen] = useState(false);
    const [selectedSkillId, setSelectedSkillId] = useState();
    const [search, setSearch] = useState('');
    const [selectedRun, setSelectedRun] = useState();
    const [versionDiff, setVersionDiff] = useState();
    const [versionOpen, setVersionOpen] = useState(false);
    const [serverForm] = Form.useForm();
    const [skillForm] = Form.useForm();
    const [runForm] = Form.useForm();
    const [versionForm] = Form.useForm();
    const servers = useQuery({ queryKey: ['mcp-servers'], queryFn: ({ signal }) => listMcpServers(signal), enabled: canMcpRead });
    const tools = useQuery({ queryKey: ['mcp-tools'], queryFn: ({ signal }) => listMcpTools(signal), enabled: canMcpRead });
    const skills = useQuery({ queryKey: ['agent-skills'], queryFn: ({ signal }) => listSkills(signal), enabled: canSkillRead });
    const detail = useQuery({ queryKey: ['agent-skill', selectedSkillId], queryFn: ({ signal }) => getSkill(selectedSkillId, signal), enabled: selectedSkillId != null });
    const runs = useQuery({ queryKey: ['agent-skill-runs', selectedSkillId], queryFn: ({ signal }) => listSkillRuns(selectedSkillId, signal), enabled: selectedSkillId != null });
    const compareVersion = useMutation({ mutationFn: ({ from, to }) => diffSkillVersions(selectedSkillId, from, to), onSuccess: setVersionDiff });
    const saveVersion = useMutation({ mutationFn: (payload) => createSkillVersion(selectedSkillId, payload), onSuccess: () => { setVersionOpen(false); versionForm.resetFields(); void queryClient.invalidateQueries({ queryKey: ['agent-skill', selectedSkillId] }); } });
    const currentVersion = detail.data?.versions.find((item) => item.version === detail.data?.current_version);
    const filteredSkills = useMemo(() => {
        const keyword = search.trim().toLowerCase();
        if (!keyword)
            return skills.data ?? [];
        return (skills.data ?? []).filter((item) => `${item.name} ${item.skill_key} ${item.description}`.toLowerCase().includes(keyword));
    }, [search, skills.data]);
    const refresh = async () => {
        await Promise.all([
            queryClient.invalidateQueries({ queryKey: ['mcp-servers'] }),
            queryClient.invalidateQueries({ queryKey: ['mcp-tools'] }),
            queryClient.invalidateQueries({ queryKey: ['agent-skills'] }),
            queryClient.invalidateQueries({ queryKey: ['agent-skill', selectedSkillId] }),
            queryClient.invalidateQueries({ queryKey: ['agent-skill-runs', selectedSkillId] }),
        ]);
    };
    const action = useMutation({
        mutationFn: (work) => work(),
        onSuccess: refresh,
        onError: (error) => message.error(errorText(error)),
    });
    const execute = useMutation({
        mutationFn: async () => {
            if (!selectedSkillId || !currentVersion)
                throw new Error('请先选择 Skill');
            const values = await runForm.validateFields();
            return runSkill(selectedSkillId, {
                input: parseSchemaInput(currentVersion.input_schema, values.input ?? {}),
                agent_name: values.agent_name,
                idempotency_key: crypto.randomUUID(),
            });
        },
        onSuccess: async (result) => { setSelectedRun(result); await refresh(); },
        onError: (error) => message.error(errorText(error)),
    });
    const submitServer = async () => {
        const values = await serverForm.validateFields();
        await createMcpServer({ ...values, transport_type: 'STREAMABLE_HTTP', authentication_type: values.credential_reference ? 'BEARER_ENV' : 'NONE', allowed_tools: [], denied_tools: [], allowed_resources: {}, timeout_seconds: 10, max_retries: 1, concurrency_limit: 2 });
        setServerOpen(false);
        serverForm.resetFields();
        await refresh();
    };
    const submitSkill = async () => {
        const values = await skillForm.validateFields();
        let version;
        try {
            version = JSON.parse(values.version_json);
        }
        catch {
            message.error('版本配置不是有效 JSON');
            return;
        }
        await createSkill({ skill_key: values.skill_key, name: values.name, description: values.description, version });
        setSkillOpen(false);
        skillForm.resetFields();
        await refresh();
    };
    return _jsxs("section", { className: "nv-page", children: [_jsx(Alert, { type: "warning", showIcon: true, message: "\u5916\u90E8\u80FD\u529B\u9ED8\u8BA4\u5173\u95ED", description: "MCP \u4E0E Skill \u90FD\u8981\u7ECF\u8FC7\u670D\u52A1\u7AEF\u5BA1\u6838\u3001IAM\u3001\u79DF\u6237\u7B56\u7565\u3001Agent \u548C Tool \u767D\u540D\u5355\u6821\u9A8C\u3002\u624B\u52A8\u8FD0\u884C\u59CB\u7EC8\u53EF\u7528\uFF1BChat \u81EA\u52A8\u9009\u62E9\u4EC5\u5728\u670D\u52A1\u7AEF SKILL_CHAT_ENABLED \u7070\u5EA6\u5F00\u5173\u5F00\u542F\u65F6\u751F\u6548\u3002" }), _jsx(Tabs, { items: [
                    ...(canMcpRead ? [{
                            key: 'servers', label: 'MCP Servers', children: _jsx(Card, { extra: _jsx(Button, { disabled: !canMcpManage, onClick: () => setServerOpen(true), children: "\u65B0\u589E Server" }), children: _jsx(Table, { rowKey: "id", loading: servers.isPending, dataSource: servers.data ?? [], pagination: false, columns: [
                                        { title: 'Server', dataIndex: 'display_name' }, { title: 'Endpoint', dataIndex: 'endpoint', ellipsis: true },
                                        { title: '审核', dataIndex: 'approval_status', render: (value) => _jsx(Tag, { children: value }) },
                                        { title: '健康', dataIndex: 'health_status', render: (value) => _jsx(Tag, { children: value }) },
                                        {
                                            title: '操作', render: (_, row) => _jsxs(Space, { wrap: true, children: [_jsx(Button, { size: "small", disabled: !canMcpManage, onClick: () => action.mutate(() => probeMcpServer(row.id)), children: "\u63A2\u6D4B" }), _jsx(Button, { size: "small", disabled: !canMcpManage, onClick: () => action.mutate(() => discoverMcpTools(row.id)), children: "\u53D1\u73B0" }), _jsx(Button, { size: "small", disabled: !canMcpManage, onClick: () => action.mutate(() => reviewMcpServer(row.id, true)), children: "\u5BA1\u6838" }), _jsx(Button, { size: "small", disabled: !canMcpManage || row.health_status !== 'HEALTHY', onClick: () => action.mutate(() => setMcpServerEnabled(row.id, !row.enabled)), children: row.enabled ? '停用' : '启用' })] })
                                        },
                                    ] }) })
                        },
                        {
                            key: 'tools', label: 'Tool Registry', children: _jsx(Card, { children: _jsx(Table, { rowKey: "id", loading: tools.isPending, dataSource: tools.data ?? [], pagination: false, columns: [
                                        { title: '工具', dataIndex: 'qualified_name' }, { title: '风险', dataIndex: 'risk_level', render: (value) => _jsx(Tag, { color: "green", children: value }) },
                                        { title: 'Schema', dataIndex: 'schema_hash', render: (value) => _jsx(Text, { code: true, children: value.slice(0, 12) }) },
                                        { title: '状态', dataIndex: 'approval_status', render: (value) => _jsx(Tag, { children: value }) },
                                        { title: '操作', render: (_, row) => _jsx(Button, { size: "small", disabled: !canMcpManage || row.approval_status === 'APPROVED', onClick: () => action.mutate(() => reviewMcpTool(row.id, true)), children: "\u5BA1\u6838\u53EA\u8BFB\u7248\u672C" }) },
                                    ] }) })
                        }] : []),
                    ...(canSkillRead ? [{
                            key: 'skills',
                            label: 'Agent Skills',
                            children: (_jsx(Card, { className: "[&_.ant-card-head-wrapper]:gap-4", title: _jsx(Input.Search, { allowClear: true, className: "max-w-sm", placeholder: "\u641C\u7D22\u540D\u79F0\u3001Key \u6216\u8BF4\u660E", onSearch: setSearch, onChange: (event) => setSearch(event.target.value) }), extra: _jsxs(Space, { wrap: true, children: [_jsx(Button, { disabled: !canSkillManage, loading: action.isPending, onClick: () => action.mutate(async () => {
                                                const results = await importSkillTemplates();
                                                message.success(results.map((item) => `${item.skill_key}: ${item.status}`).join('；'));
                                            }), children: "\u5BFC\u5165\u5185\u7F6E\u6A21\u677F" }), _jsx(Upload, { accept: ".zip", maxCount: 1, showUploadList: false, disabled: !canSkillManage, beforeUpload: (file) => {
                                                action.mutate(async () => {
                                                    const result = await importSkillPackage(file);
                                                    message.success(`${result.skill_key}: ${result.status}`);
                                                });
                                                return Upload.LIST_IGNORE;
                                            }, children: _jsx(Button, { disabled: !canSkillManage, loading: action.isPending, children: "\u5BFC\u5165 Skill \u5305" }) }), _jsx(Button, { disabled: !canSkillManage, onClick: () => setSkillOpen(true), children: "\u65B0\u589E Skill" })] }), children: _jsx(Table, { rowKey: "id", loading: skills.isPending, dataSource: filteredSkills, pagination: { pageSize: 10 }, columns: [
                                        { title: 'Skill', dataIndex: 'name' },
                                        { title: 'Key', dataIndex: 'skill_key' },
                                        { title: '版本', dataIndex: 'current_version' },
                                        {
                                            title: '审核',
                                            dataIndex: 'approval_status',
                                            render: (value) => _jsx(Tag, { children: value }),
                                        },
                                        {
                                            title: '启用',
                                            dataIndex: 'enabled',
                                            render: (value) => (_jsx(Tag, { color: value ? 'green' : 'default', children: value ? '是' : '否' })),
                                        },
                                        {
                                            title: '操作',
                                            render: (_, row) => (_jsxs(Space, { wrap: true, children: [_jsx(Button, { size: "small", onClick: () => {
                                                            setSelectedSkillId(row.id);
                                                            setSelectedRun(undefined);
                                                        }, children: "\u8BE6\u60C5 / \u8FD0\u884C" }), _jsx(Button, { size: "small", disabled: !canSkillManage || row.approval_status === 'APPROVED', onClick: () => action.mutate(() => reviewSkill(row.id, true)), children: "\u5BA1\u6838" }), _jsx(Button, { size: "small", disabled: !canSkillManage || row.approval_status !== 'APPROVED', onClick: () => action.mutate(() => setSkillEnabled(row.id, !row.enabled)), children: row.enabled ? '停用' : '启用' }), _jsx(Button, { size: "small", danger: true, disabled: !canSkillManage, onClick: () => action.mutate(() => setSkillDeprecated(row.id, row.approval_status !== 'DEPRECATED')), children: row.approval_status === 'DEPRECATED' ? '撤销弃用' : '标记弃用' })] })),
                                        },
                                    ] }) })),
                        }] : []),
                ] }), _jsxs(Modal, { title: "\u65B0\u589E MCP Server", open: serverOpen, onCancel: () => setServerOpen(false), onOk: submitServer, children: [_jsx(Paragraph, { type: "secondary", children: "Endpoint \u5FC5\u987B\u5148\u52A0\u5165\u90E8\u7F72\u57DF\u540D\u767D\u540D\u5355\uFF1B\u8FD9\u91CC\u53EA\u586B\u5199 Secret \u73AF\u5883\u53D8\u91CF\u540D\u3002" }), _jsxs(Form, { layout: "vertical", form: serverForm, children: [_jsx(Form.Item, { name: "server_key", label: "Server Key", rules: [{ required: true }], children: _jsx(Input, {}) }), _jsx(Form.Item, { name: "display_name", label: "\u540D\u79F0", rules: [{ required: true }], children: _jsx(Input, {}) }), _jsx(Form.Item, { name: "description", label: "\u8BF4\u660E", children: _jsx(Input.TextArea, {}) }), _jsx(Form.Item, { name: "endpoint", label: "HTTPS Endpoint", rules: [{ required: true, type: 'url' }], children: _jsx(Input, {}) }), _jsx(Form.Item, { name: "credential_reference", label: "Secret \u73AF\u5883\u53D8\u91CF\u540D", children: _jsx(Input, { placeholder: "MCP_VENDOR_TOKEN" }) })] })] }), _jsxs(Modal, { width: 760, title: "\u65B0\u589E\u53EA\u8BFB Skill", open: skillOpen, onCancel: () => setSkillOpen(false), onOk: submitSkill, children: [_jsx(Alert, { className: "mb-3", type: "info", message: "\u5B8C\u6574\u7248\u672C\u914D\u7F6E\u91C7\u7528\u4E25\u683C JSON", description: "\u540E\u7AEF\u4ECD\u4F1A\u6821\u9A8C Schema\u3001Agent\u3001Tool\u3001IAM \u6743\u9650\u548C READ_ONLY \u98CE\u9669\u7B49\u7EA7\u3002" }), _jsxs(Form, { layout: "vertical", form: skillForm, children: [_jsx(Form.Item, { name: "skill_key", label: "Skill Key", rules: [{ required: true }], children: _jsx(Input, {}) }), _jsx(Form.Item, { name: "name", label: "\u540D\u79F0", rules: [{ required: true }], children: _jsx(Input, {}) }), _jsx(Form.Item, { name: "description", label: "\u8BF4\u660E", rules: [{ required: true }], children: _jsx(Input, {}) }), _jsx(Form.Item, { name: "version_json", label: "\u7248\u672C\u914D\u7F6E JSON", rules: [{ required: true }], children: _jsx(Input.TextArea, { rows: 14 }) })] })] }), _jsx(Drawer, { width: 900, title: detail.data ? `${detail.data.name} · ${detail.data.skill_key}` : 'Skill 详情', open: selectedSkillId != null, onClose: () => setSelectedSkillId(undefined), children: detail.isPending ? _jsx(Card, { loading: true }) : currentVersion ? _jsx(Tabs, { items: [
                        {
                            key: 'config', label: '版本与配置', children: _jsxs(Space, { direction: "vertical", className: "w-full", size: "middle", children: [_jsx(Button, { disabled: !canSkillManage, onClick: () => { versionForm.setFieldValue('version_json', json({ instructions: currentVersion.instructions, input_schema: currentVersion.input_schema, output_schema: currentVersion.output_schema, allowed_agents: currentVersion.allowed_agents, required_permissions: currentVersion.required_permissions, allowed_tools: currentVersion.allowed_tools, required_evidence: currentVersion.required_evidence, risk_level: currentVersion.risk_level, timeout_seconds: currentVersion.timeout_seconds, token_budget: currentVersion.token_budget, source_format: currentVersion.source_format, source_metadata: currentVersion.source_metadata, resources: currentVersion.resources })); setVersionOpen(true); }, children: "\u57FA\u4E8E\u5F53\u524D\u914D\u7F6E\u521B\u5EFA\u65B0\u7248\u672C" }), _jsx(Descriptions, { bordered: true, column: 2, items: [
                                            { key: 'version', label: '当前版本', children: `v${currentVersion.version}` }, { key: 'approval', label: '审核', children: currentVersion.approval_status },
                                            { key: 'source', label: '来源格式', children: currentVersion.source_format }, { key: 'references', label: 'References', children: Object.keys(currentVersion.resources ?? {}).join(', ') || '-' },
                                            { key: 'agents', label: 'Agents', children: currentVersion.allowed_agents.join(', ') }, { key: 'tools', label: 'Tools', children: currentVersion.allowed_tools.join(', ') },
                                            { key: 'permissions', label: '权限', children: currentVersion.required_permissions.join(', ') }, { key: 'limits', label: '约束', children: `${currentVersion.timeout_seconds}s / ${currentVersion.token_budget} tokens / ${currentVersion.risk_level}` },
                                            { key: 'dependencies', label: 'Skill 依赖', children: Array.isArray(currentVersion.source_metadata.dependencies) ? currentVersion.source_metadata.dependencies.join(', ') || '-' : '-' },
                                        ] }), _jsxs("div", { children: [_jsx(Title, { level: 5, children: "SKILL.md" }), _jsx("pre", { className: "max-h-[32rem] overflow-auto nv-code-plain", children: `---\n${json(currentVersion.source_metadata ?? {})}\n---\n\n${currentVersion.instructions}` })] }), _jsxs("div", { children: [_jsx(Title, { level: 5, children: "References" }), Object.entries(currentVersion.resources ?? {}).length ? _jsx(Tabs, { items: Object.entries(currentVersion.resources).map(([path, content]) => ({ key: path, label: path.split('/').at(-1), children: _jsx("pre", { className: "max-h-80 overflow-auto nv-code-plain", children: content }) })) }) : _jsx(Empty, { image: Empty.PRESENTED_IMAGE_SIMPLE, description: "\u65E0 Reference" })] }), _jsxs("div", { children: [_jsx(Title, { level: 5, children: "Input Schema" }), _jsx("pre", { className: "nv-code-plain", children: json(currentVersion.input_schema) })] }), _jsxs("div", { children: [_jsx(Title, { level: 5, children: "Output Schema" }), _jsx("pre", { className: "nv-code-plain", children: json(currentVersion.output_schema) })] }), _jsx(Title, { level: 5, children: "\u7248\u672C\u5386\u53F2" }), _jsx(Table, { rowKey: "id", size: "small", pagination: false, dataSource: detail.data?.versions ?? [], columns: [{ title: '版本', dataIndex: 'version' }, { title: '格式', dataIndex: 'source_format' }, { title: '审核', dataIndex: 'approval_status' }, { title: 'Hash', dataIndex: 'content_hash', render: (value) => _jsx(Text, { code: true, children: value.slice(0, 16) }) }, { title: '创建时间', dataIndex: 'created_at' }, { title: '操作', render: (_, row) => _jsx(Space, { children: row.version === currentVersion.version ? '-' : _jsxs(_Fragment, { children: [_jsx(Button, { size: "small", loading: compareVersion.isPending, onClick: () => compareVersion.mutate({ from: row.version, to: currentVersion.version }), children: "Diff" }), _jsx(Button, { size: "small", danger: true, disabled: !canSkillManage, onClick: () => action.mutate(() => rollbackSkill(selectedSkillId, row.version)), children: "\u56DE\u6EDA\u5230\u6B64\u7248\u672C" })] }) }) }] })] })
                        },
                        { key: 'run', label: '手动运行', children: canSkillRun ? _jsxs(Space, { direction: "vertical", className: "w-full", size: "middle", children: [_jsx(Alert, { type: "info", showIcon: true, message: "\u540C\u6B65 HTTP \u6267\u884C", description: "\u9875\u9762\u4F1A\u7B49\u5F85\u63A5\u53E3\u8FD4\u56DE\uFF1B\u5173\u95ED\u9875\u9762\u6216 HTTP \u65AD\u5F00\u4E0D\u4EE3\u8868\u4E0B\u6E38 Tool \u5DF2\u505C\u6B62\uFF0C\u6700\u7EC8\u72B6\u6001\u4EE5\u8FD0\u884C\u8BB0\u5F55\u4E3A\u51C6\u3002" }), _jsxs(Form, { form: runForm, layout: "vertical", initialValues: { agent_name: currentVersion.allowed_agents[0] }, children: [_jsx(Form.Item, { name: "agent_name", label: "\u4E13\u4E1A Agent", rules: [{ required: true }], children: _jsx(Select, { options: currentVersion.allowed_agents.map((value) => ({ value, label: value })) }) }), _jsx(Title, { level: 5, children: "\u8F93\u5165\u53C2\u6570" }), Object.entries(currentVersion.input_schema.properties ?? {}).map(([name, schema]) => _jsx(Form.Item, { name: ['input', name], label: schema.description || name, rules: [{ required: currentVersion.input_schema.required?.includes(name) }], children: inputForSchema(schema) }, name)), _jsx(Button, { type: "primary", loading: execute.isPending, disabled: !detail.data?.enabled || detail.data.approval_status !== 'APPROVED', onClick: () => execute.mutate(), children: "\u8FD0\u884C Skill" })] }), selectedRun && _jsx(RunDetail, { run: selectedRun })] }) : _jsx(Alert, { type: "warning", message: "\u7F3A\u5C11 copilot:skill:run \u6743\u9650" }) },
                        { key: 'history', label: `运行历史 (${runs.data?.length ?? 0})`, children: _jsx(Table, { rowKey: "id", loading: runs.isPending, dataSource: runs.data ?? [], pagination: { pageSize: 10 }, expandable: { expandedRowRender: (run) => _jsx(RunDetail, { run: run }) }, columns: [{ title: 'Run ID', dataIndex: 'id' }, { title: '状态', dataIndex: 'status', render: (value) => _jsx(Tag, { color: value === 'SUCCEEDED' ? 'green' : value === 'FAILED' ? 'red' : 'blue', children: value }) }, { title: '版本', dataIndex: 'skill_version' }, { title: '开始', dataIndex: 'started_at' }, { title: '错误', dataIndex: 'safe_error', ellipsis: true }] }) },
                    ] }) : _jsx(Empty, { description: "Skill \u5F53\u524D\u7248\u672C\u4E0D\u5B58\u5728" }) }), _jsx(Modal, { width: 860, title: versionDiff ? `版本 Diff：v${versionDiff.from_version} → v${versionDiff.to_version}` : '版本 Diff', open: versionDiff != null, onCancel: () => setVersionDiff(undefined), footer: null, children: versionDiff ? _jsxs(Space, { direction: "vertical", className: "w-full", children: [_jsxs("div", { children: ["\u53D8\u66F4\u5B57\u6BB5\uFF1A", versionDiff.changed_fields.join('、') || '无'] }), _jsx("pre", { className: "nv-code", children: versionDiff.instructions_diff.join('\n') || 'Instructions 无变化' })] }) : null }), _jsxs(Modal, { width: 820, title: "\u521B\u5EFA\u5F85\u5BA1\u6838 SkillVersion", open: versionOpen, onCancel: () => setVersionOpen(false), confirmLoading: saveVersion.isPending, onOk: () => versionForm.validateFields().then(({ version_json }) => saveVersion.mutate(JSON.parse(version_json))), children: [_jsx(Alert, { className: "mb-3", type: "warning", showIcon: true, message: "\u65B0\u7248\u672C\u9ED8\u8BA4\u5F85\u5BA1\u6838\u4E14 Skill \u4F1A\u505C\u7528", description: "\u5DF2\u8FD0\u884C\u4EFB\u52A1\u7EE7\u7EED\u4F7F\u7528\u539F\u56FA\u5B9A\u7248\u672C\uFF1B\u7F16\u8F91\u4E0D\u4F1A\u8986\u76D6\u5DF2\u53D1\u5E03\u5FEB\u7167\u3002" }), _jsx(Form, { form: versionForm, layout: "vertical", className: "nv-form-stack", children: _jsx(Form.Item, { name: "version_json", label: "\u5B8C\u6574\u7248\u672C JSON", rules: [{ required: true }], children: _jsx(Input.TextArea, { rows: 18 }) }) })] })] });
}
