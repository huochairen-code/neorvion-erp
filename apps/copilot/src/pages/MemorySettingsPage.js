import { jsx as _jsx, jsxs as _jsxs, Fragment as _Fragment } from "react/jsx-runtime";
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Alert, Button, Card, Empty, Form, Input, Modal, Select, Switch, Table, Tag, Typography, message } from 'antd';
import { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { confirmMemory, deleteMemory, getMemorySettings, listMemories, listMemoryJobs, openMemorySource, patchMemory, patchMemoryGrant, patchMemorySettings, rejectMemory, shareMemory, } from '@/api/memories';
import { getCurrentIdentity } from '@/api/proposals';
import { useCopilotStore } from '@/store';
const { Text } = Typography;
const TYPE_LABEL = {
    USER_PREFERENCE: '用户偏好',
    USER_PROFILE: '用户背景',
    BUSINESS_PREFERENCE: '业务偏好',
    WORKFLOW_PREFERENCE: '工作习惯',
    USER_CONSTRAINT: '长期约束',
};
const STATUS_COLOR = {
    ACTIVE: 'green',
    CANDIDATE: 'gold',
    SUPERSEDED: 'default',
    DELETED: 'red',
};
export default function MemorySettingsPage() {
    const tenantId = useCopilotStore((s) => s.tenantId);
    const setSelectedId = useCopilotStore((s) => s.setSelectedId);
    const navigate = useNavigate();
    const query = useQueryClient();
    const [memoryType, setMemoryType] = useState();
    const [status, setStatus] = useState();
    const [editing, setEditing] = useState();
    const [form] = Form.useForm();
    const key = ['tenant', tenantId, 'memories'];
    const identity = useQuery({
        queryKey: ['tenant', tenantId, 'copilot-current-identity'],
        queryFn: ({ signal }) => getCurrentIdentity(signal),
        enabled: tenantId != null,
    });
    const settings = useQuery({
        queryKey: [...key, 'settings'],
        queryFn: ({ signal }) => getMemorySettings(signal),
        enabled: tenantId != null,
    });
    const memories = useQuery({
        queryKey: [...key, 'list', memoryType, status],
        queryFn: ({ signal }) => listMemories(signal, { memory_type: memoryType, status, page_size: 50 }),
        enabled: tenantId != null,
    });
    const canViewJobs = Boolean(identity.data?.permissions.includes('copilot:governance:read'));
    const jobs = useQuery({
        queryKey: [...key, 'jobs'],
        queryFn: ({ signal }) => listMemoryJobs(signal),
        enabled: tenantId != null && canViewJobs,
    });
    const refresh = () => void query.invalidateQueries({ queryKey: key });
    const toggle = useMutation({
        mutationFn: (auto_extract_enabled) => patchMemorySettings({ auto_extract_enabled }),
        onSuccess: refresh,
    });
    const toggleShare = useMutation({
        mutationFn: (cross_service_share_enabled) => patchMemorySettings({ cross_service_share_enabled }),
        onSuccess: refresh,
    });
    const grantKnowledge = useMutation({
        mutationFn: (enabled) => patchMemoryGrant('knowledge', enabled),
        onSuccess: () => {
            message.success('已更新 Knowledge 共享授权');
            refresh();
        },
    });
    const share = useMutation({
        mutationFn: ({ id, enabled }) => shareMemory(id, 'knowledge', enabled),
        onSuccess: (_data, variables) => {
            message.success(variables.enabled ? '已授权 Knowledge 读取该记忆' : '已撤销 Knowledge 读取');
            refresh();
        },
    });
    const confirm = useMutation({
        mutationFn: confirmMemory,
        onSuccess: () => {
            message.success('已确认并生效');
            refresh();
        },
    });
    const reject = useMutation({
        mutationFn: rejectMemory,
        onSuccess: () => {
            message.success('已拒绝该候选记忆');
            refresh();
        },
    });
    const remove = useMutation({
        mutationFn: deleteMemory,
        onSuccess: () => {
            message.success('已删除。关闭自动提取不会执行这一步。');
            refresh();
        },
    });
    const save = useMutation({
        mutationFn: ({ id, content }) => patchMemory(id, { content }),
        onSuccess: () => {
            setEditing(undefined);
            refresh();
        },
    });
    const openSource = async (row) => {
        const source = row.sources.find((item) => item.conversation_accessible && item.conversation_id);
        if (!source?.conversation_id) {
            message.warning('来源会话已删除或无权查看');
            return;
        }
        try {
            const result = await openMemorySource(row.id, source.conversation_id);
            setSelectedId(result.conversation_id);
            navigate(`/chat/${result.conversation_id}`);
        }
        catch {
            message.warning('来源会话已删除或无权查看');
        }
    };
    return (_jsx("div", { className: "nv-page-body copilot-scroll", children: _jsxs("section", { className: "nv-page", children: [_jsx("header", { className: "nv-page-header", children: _jsxs("div", { children: [_jsx("h1", { children: "\u8BB0\u5FC6\u7BA1\u7406" }), _jsx("p", { children: "\u957F\u671F\u504F\u597D\u53EA\u5C5E\u4E8E\u5F53\u524D\u79DF\u6237\u4E0B\u7684\u4F60\u81EA\u5DF1\u3002\u5173\u95ED\u81EA\u52A8\u63D0\u53D6\u6216\u8DE8\u670D\u52A1\u5171\u4EAB\u90FD\u4E0D\u4F1A\u5220\u9664\u5DF2\u6709\u8BB0\u5FC6\u3002" })] }) }), _jsx(Alert, { type: "info", showIcon: true, message: "\u81EA\u52A8\u63D0\u53D6\u3001\u8DE8\u670D\u52A1\u5171\u4EAB\u548C\u5220\u9664\u662F\u4E09\u4EF6\u4E0D\u540C\u7684\u4E8B", description: "\u5173\u95ED\u81EA\u52A8\u63D0\u53D6\u540E\uFF0C\u65B0\u5BF9\u8BDD\u4E0D\u518D\u521B\u5EFA\u63D0\u53D6\u4EFB\u52A1\u3002\u5173\u95ED\u5171\u4EAB\u540E\uFF0CKnowledge \u7B49\u5176\u4ED6\u670D\u52A1\u4E0D\u80FD\u518D\u8BFB\u53D6\u4E2A\u4EBA\u5171\u4EAB\u8BB0\u5FC6\uFF0C\u4F46 Copilot \u672C\u5730\u79C1\u6709\u8BB0\u5FC6\u4ECD\u53EF\u7528\u3002\u5220\u9664\u624D\u4F1A\u7559\u4E0B\u5893\u7891\u3002" }), _jsx(Card, { title: "\u63D0\u53D6\u4E0E\u5171\u4EAB", className: "nv-page-section", children: _jsxs("div", { className: "nv-stack", children: [_jsxs("div", { className: "nv-actions", children: [_jsx(Text, { children: "\u81EA\u52A8\u8BB0\u5FC6\u63D0\u53D6" }), _jsx(Switch, { checked: settings.data?.auto_extract_enabled ?? true, loading: toggle.isPending, onChange: (checked) => toggle.mutate(checked) })] }), _jsxs("div", { className: "nv-actions", children: [_jsx(Text, { children: "\u8DE8\u670D\u52A1\u5171\u4EAB\u8BB0\u5FC6" }), _jsx(Switch, { checked: settings.data?.cross_service_share_enabled ?? false, loading: toggleShare.isPending, onChange: (checked) => toggleShare.mutate(checked) }), _jsx(Button, { size: "small", onClick: () => grantKnowledge.mutate(true), loading: grantKnowledge.isPending, children: "\u6388\u6743 Knowledge" }), _jsx(Button, { size: "small", onClick: () => grantKnowledge.mutate(false), loading: grantKnowledge.isPending, children: "\u64A4\u9500 Knowledge" })] })] }) }), _jsx(Card, { title: "\u7B5B\u9009\u6761\u4EF6", size: "small", className: "nv-page-section", children: _jsxs(Form, { layout: "inline", className: "nv-filter-bar", children: [_jsx(Form.Item, { children: _jsx(Select, { allowClear: true, placeholder: "\u8BB0\u5FC6\u7C7B\u578B", style: { width: 160 }, value: memoryType, onChange: setMemoryType, options: Object.entries(TYPE_LABEL).map(([value, label]) => ({ value, label })) }) }), _jsx(Form.Item, { children: _jsx(Select, { allowClear: true, placeholder: "\u72B6\u6001", style: { width: 128 }, value: status, onChange: setStatus, options: [
                                        { value: 'ACTIVE', label: '有效' },
                                        { value: 'CANDIDATE', label: '待确认' },
                                        { value: 'SUPERSEDED', label: '已替代' },
                                        { value: 'DELETED', label: '已删除' },
                                    ] }) })] }) }), _jsx(Card, { title: "\u8BB0\u5FC6\u5217\u8868", className: "nv-page-section", children: (memories.data?.items.length ?? 0) ? (_jsx(Table, { size: "middle", scroll: { x: 1400 }, rowKey: "id", dataSource: memories.data?.items, pagination: { pageSize: 10 }, columns: [
                            { title: '类型', dataIndex: 'memory_type', render: (value) => TYPE_LABEL[value] ?? value },
                            { title: 'Key', dataIndex: 'memory_key' },
                            { title: '作用域', dataIndex: 'scope', render: (value) => value || 'SERVICE_PRIVATE' },
                            { title: '来源服务', dataIndex: 'source_service', render: (value) => value || 'copilot' },
                            {
                                title: '允许的服务',
                                dataIndex: 'allowed_services',
                                render: (value) => (value?.length ? value.join(', ') : '-'),
                            },
                            { title: '内容', dataIndex: 'content' },
                            {
                                title: '状态',
                                dataIndex: 'status',
                                render: (value) => _jsx(Tag, { color: STATUS_COLOR[value], children: value }),
                            },
                            {
                                title: '来源会话',
                                render: (_, row) => {
                                    const source = row.sources.find((item) => item.conversation_id);
                                    if (!source?.conversation_id)
                                        return '无';
                                    if (!source.conversation_accessible)
                                        return '已删除或无权查看';
                                    return (_jsxs(Button, { type: "link", size: "small", onClick: () => void openSource(row), children: ["#", source.conversation_id] }));
                                },
                            },
                            {
                                title: '确认时间',
                                dataIndex: 'last_confirmed_at',
                                render: (value) => (value ? value.replace('T', ' ').slice(0, 19) : '-'),
                            },
                            {
                                title: '创建时间',
                                dataIndex: 'created_at',
                                render: (value) => value.replace('T', ' ').slice(0, 19),
                            },
                            {
                                title: '操作',
                                render: (_, row) => (_jsxs("div", { className: "nv-actions", children: [row.status === 'CANDIDATE' ? (_jsxs(_Fragment, { children: [_jsx(Button, { size: "small", type: "primary", onClick: () => confirm.mutate(row.id), children: "\u786E\u8BA4" }), _jsx(Button, { size: "small", onClick: () => reject.mutate(row.id), children: "\u62D2\u7EDD" })] })) : null, row.status === 'ACTIVE' || row.status === 'CANDIDATE' ? (_jsxs(_Fragment, { children: [_jsx(Button, { size: "small", onClick: () => {
                                                        setEditing(row);
                                                        form.setFieldsValue({ content: row.content });
                                                    }, children: "\u7F16\u8F91" }), _jsx(Button, { size: "small", onClick: () => share.mutate({ id: row.id, enabled: true }), children: "\u6388\u6743 Knowledge" }), _jsx(Button, { size: "small", onClick: () => share.mutate({ id: row.id, enabled: false }), children: "\u64A4\u9500\u5171\u4EAB" }), _jsx(Button, { size: "small", danger: true, onClick: () => remove.mutate(row.id), children: "\u5220\u9664" })] })) : null] })),
                            },
                        ] })) : (_jsx(Empty, { description: "\u8FD8\u6CA1\u6709\u957F\u671F\u8BB0\u5FC6" })) }), canViewJobs ? (_jsx(Card, { title: "\u63D0\u53D6\u4EFB\u52A1\u8BB0\u5F55", className: "nv-page-section", children: _jsx(Table, { size: "middle", scroll: { x: 960 }, rowKey: "id", dataSource: jobs.data?.items ?? [], pagination: { pageSize: 8 }, columns: [
                            { title: '任务', dataIndex: 'id' },
                            { title: '状态', dataIndex: 'status' },
                            { title: '提取数', dataIndex: 'extracted_count' },
                            { title: '跳过原因', dataIndex: 'skip_reason', render: (value) => value ?? '-' },
                            { title: '耗时(ms)', dataIndex: 'model_latency_ms', render: (value) => value ?? '-' },
                            { title: '失败原因', dataIndex: 'error_message', render: (value) => value ?? '-' },
                            { title: '重试', dataIndex: 'retry_count' },
                        ] }) })) : null, _jsx(Modal, { title: "\u7F16\u8F91\u8BB0\u5FC6", open: Boolean(editing), onCancel: () => setEditing(undefined), onOk: () => form.validateFields().then((values) => save.mutate({ id: editing.id, content: values.content })), confirmLoading: save.isPending, children: _jsx(Form, { form: form, layout: "vertical", className: "nv-form-stack", children: _jsx(Form.Item, { name: "content", label: "\u5185\u5BB9", rules: [{ required: true, max: 500 }], children: _jsx(Input.TextArea, { rows: 4 }) }) }) })] }) }));
}
