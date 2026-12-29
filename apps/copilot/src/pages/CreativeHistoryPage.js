import { jsx as _jsx, jsxs as _jsxs, Fragment as _Fragment } from "react/jsx-runtime";
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Button, Empty, Input, Pagination, Select, message } from 'antd';
import { useEffect, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { TERMINAL_CREATIVE, archiveGeneration, getGeneration, listGenerations, retryGeneration, } from '@/api/creative';
import { fetchMaterialBlob } from '@/api/materials';
import { getCurrentIdentity } from '@/api/proposals';
import { useCopilotStore } from '@/store';
const STATUS_OPTIONS = [
    { value: 'SUCCEEDED', label: '已完成' },
    { value: 'PARTIAL_SUCCESS', label: '部分成功' },
    { value: 'FAILED', label: '失败' },
    { value: 'RUNNING', label: '生成中' },
    { value: 'PENDING', label: '排队中' },
    { value: 'IMPORTING', label: '入库中' },
    { value: 'SUBMISSION_UNKNOWN', label: '提交不确定' },
    { value: 'CANCELLED', label: '已取消' },
];
const STATUS_LABEL = Object.fromEntries(STATUS_OPTIONS.map((item) => [item.value, item.label]));
function useObjectUrl(blob) {
    const [url, setUrl] = useState();
    useEffect(() => {
        if (!blob) {
            setUrl(undefined);
            return;
        }
        const next = URL.createObjectURL(blob);
        setUrl(next);
        return () => URL.revokeObjectURL(next);
    }, [blob]);
    return url;
}
function Thumb({ id }) {
    const tenantId = useCopilotStore((s) => s.tenantId);
    const query = useQuery({
        queryKey: ['tenant', tenantId, 'material-blob', id, 'preview'],
        queryFn: ({ signal }) => fetchMaterialBlob(id, 'preview', signal),
        staleTime: 5 * 60_000,
    });
    const url = useObjectUrl(query.data);
    if (!url)
        return _jsx("div", { className: "history-thumb", children: "\u2026" });
    return _jsx("img", { className: "history-thumb", src: url, alt: "" });
}
export default function CreativeHistoryPage() {
    const tenantId = useCopilotStore((s) => s.tenantId);
    const navigate = useNavigate();
    const queryClient = useQueryClient();
    const identity = useQuery({
        queryKey: ['tenant', tenantId, 'copilot-current-identity'],
        queryFn: ({ signal }) => getCurrentIdentity(signal),
        enabled: tenantId != null,
    });
    const canRead = (identity.data?.permissions ?? []).includes('copilot:creative:read');
    const canGenerate = (identity.data?.permissions ?? []).includes('copilot:creative:generate');
    const [page, setPage] = useState(1);
    const [status, setStatus] = useState();
    const [taskType, setTaskType] = useState();
    const [model, setModel] = useState();
    const [keyword, setKeyword] = useState('');
    const [createdFrom, setCreatedFrom] = useState('');
    const [createdTo, setCreatedTo] = useState('');
    const [selectedId, setSelectedId] = useState(null);
    const list = useQuery({
        queryKey: ['tenant', tenantId, 'creative-history', page, status, taskType, model, keyword, createdFrom, createdTo],
        queryFn: ({ signal }) => listGenerations({
            page,
            page_size: 10,
            status,
            task_type: taskType,
            model,
            q: keyword.trim() || undefined,
            created_from: createdFrom || undefined,
            created_to: createdTo ? `${createdTo}T23:59:59` : undefined,
        }, signal),
        enabled: tenantId != null && canRead,
    });
    const detail = useQuery({
        queryKey: ['tenant', tenantId, 'creative-history-detail', selectedId],
        queryFn: ({ signal }) => getGeneration(selectedId, signal),
        enabled: selectedId != null && canRead,
        refetchInterval: (query) => {
            const value = query.state.data?.status;
            if (!value || TERMINAL_CREATIVE.has(value))
                return false;
            return 2000;
        },
    });
    const retry = useMutation({
        mutationFn: retryGeneration,
        onSuccess: (task) => {
            void queryClient.invalidateQueries({ queryKey: ['tenant', tenantId, 'creative'] });
            navigate('/image-generation');
            message.success(`已重新排队 #${task.id}`);
        },
        onError: (error) => message.error(error.message),
    });
    const archive = useMutation({
        mutationFn: archiveGeneration,
        onSuccess: () => {
            setSelectedId(null);
            void queryClient.invalidateQueries({ queryKey: ['tenant', tenantId, 'creative'] });
            void queryClient.invalidateQueries({ queryKey: ['tenant', tenantId, 'creative-history'] });
            message.success('已从历史移除，素材仍保留');
        },
        onError: (error) => message.error(error.message),
    });
    if (!canRead) {
        return (_jsx("div", { className: "nv-page-body grid place-items-center", children: _jsx(Empty, { description: "\u6CA1\u6709\u67E5\u770B\u521B\u4F5C\u5386\u53F2\u7684\u6743\u9650" }) }));
    }
    const selected = detail.data ?? list.data?.items.find((item) => item.id === selectedId);
    return (_jsxs("div", { className: "nv-page history-page", children: [_jsx("header", { className: "nv-page-header", children: _jsxs("div", { children: [_jsx("h1", { children: "\u521B\u4F5C\u5386\u53F2" }), _jsx("p", { children: "\u5305\u542B\u5931\u8D25\u4EFB\u52A1\u3002\u5220\u9664\u5386\u53F2\u4E0D\u4F1A\u5220\u9664\u5DF2\u5165\u5E93\u7D20\u6750\u3002" })] }) }), _jsxs("div", { className: "history-toolbar", children: [_jsx(Input.Search, { allowClear: true, placeholder: "\u641C\u7D22\u63D0\u793A\u8BCD\u6216\u5931\u8D25\u539F\u56E0", onSearch: (value) => {
                            setKeyword(value);
                            setPage(1);
                        }, style: { width: 280 } }), _jsx(Select, { allowClear: true, placeholder: "\u4EFB\u52A1\u7C7B\u578B", options: [
                            { value: 'IMAGE_GENERATION', label: '图片生成' },
                            { value: 'IMAGE_EDIT', label: '图片编辑' },
                        ], value: taskType, onChange: (value) => {
                            setTaskType(value);
                            setPage(1);
                        }, style: { width: 140 } }), _jsx(Select, { allowClear: true, placeholder: "\u72B6\u6001", options: STATUS_OPTIONS, value: status, onChange: (value) => {
                            setStatus(value);
                            setPage(1);
                        }, style: { width: 160 } }), _jsx(Select, { allowClear: true, placeholder: "\u6A21\u578B", options: [
                            { value: 'wan2.6-t2i', label: 'wan2.6-t2i' },
                            { value: 'wan2.6-image', label: 'wan2.6-image' },
                        ], value: model, onChange: (value) => {
                            setModel(value);
                            setPage(1);
                        }, style: { width: 160 } }), _jsx(Input, { type: "date", value: createdFrom, onChange: (event) => {
                            setCreatedFrom(event.target.value);
                            setPage(1);
                        }, style: { width: 150 }, "aria-label": "\u5F00\u59CB\u65E5\u671F" }), _jsx(Input, { type: "date", value: createdTo, onChange: (event) => {
                            setCreatedTo(event.target.value);
                            setPage(1);
                        }, style: { width: 150 }, "aria-label": "\u7ED3\u675F\u65E5\u671F" })] }), _jsxs("div", { className: "history-body", children: [_jsxs("div", { className: "history-list copilot-scroll", children: [list.isError ? (_jsx(Empty, { description: list.error instanceof Error ? list.error.message : '加载失败' })) : (list.data?.items ?? []).length === 0 ? (_jsx(Empty, { description: "\u8FD8\u6CA1\u6709\u521B\u4F5C\u8BB0\u5F55" })) : (list.data?.items.map((item) => (_jsxs("button", { type: "button", className: `history-row ${selectedId === item.id ? 'active' : ''}`, onClick: () => setSelectedId(item.id), children: [item.results[0] ? _jsx(Thumb, { id: item.results[0].material_id }) : _jsx("div", { className: "history-thumb" }), _jsxs("div", { className: "min-w-0", children: [_jsx("div", { className: "truncate", children: item.prompt }), _jsxs("div", { className: "history-meta", children: [STATUS_LABEL[item.status] ?? item.status, " \u00B7 ", item.model, " \u00B7", ' ', new Date(item.created_at).toLocaleString()] })] })] }, item.id)))), _jsx(Pagination, { size: "small", current: page, pageSize: 10, total: list.data?.total ?? 0, onChange: setPage, showSizeChanger: false })] }), _jsx("aside", { className: "history-detail copilot-scroll", children: !selected ? (_jsx(Empty, { description: "\u9009\u62E9\u4E00\u6761\u8BB0\u5F55" })) : (_jsxs(_Fragment, { children: [_jsx("h2", { children: STATUS_LABEL[selected.status] ?? selected.status }), _jsx("p", { children: selected.prompt }), selected.negative_prompt ? _jsxs("p", { children: ["\u53CD\u5411\uFF1A", selected.negative_prompt] }) : null, _jsxs("dl", { className: "history-dl", children: [_jsx("dt", { children: "\u7C7B\u578B" }), _jsx("dd", { children: selected.task_type === 'IMAGE_EDIT' ? '图片编辑' : '图片生成' }), _jsx("dt", { children: "\u6A21\u578B" }), _jsx("dd", { children: selected.model }), _jsx("dt", { children: "\u5C3A\u5BF8" }), _jsx("dd", { children: selected.parameters.size ?? '-' }), _jsx("dt", { children: "\u6570\u91CF" }), _jsxs("dd", { children: [selected.results.length, " / ", selected.expected_count] }), _jsx("dt", { children: "\u8017\u65F6" }), _jsx("dd", { children: selected.duration_ms != null ? `${Math.round(selected.duration_ms / 1000)}s` : '-' }), _jsx("dt", { children: "Trace" }), _jsx("dd", { className: "break-all", children: selected.trace_id ?? '-' }), _jsx("dt", { children: "\u4F9B\u5E94\u5546\u8BF7\u6C42" }), _jsx("dd", { className: "break-all", children: selected.provider_request_id ?? '-' })] }), selected.error_message ? _jsx("p", { className: "studio-error", children: selected.error_message }) : null, (selected.inputs ?? []).length ? (_jsx("div", { className: "studio-results", children: selected.inputs.map((item) => (_jsxs("article", { className: "studio-result", children: [_jsx(Thumb, { id: item.material_id }), _jsx("span", { children: item.input_role === 'PRIMARY' ? '主图' : `参考 ${item.input_index + 1}` })] }, `${item.material_id}-${item.input_index}`))) })) : null, _jsx("div", { className: "studio-results", children: selected.results.map((item) => (_jsxs("article", { className: "studio-result", children: [_jsx(Thumb, { id: item.material_id }), _jsxs(Link, { to: "/materials", children: ["\u7D20\u6750 #", item.material_id] })] }, item.material_id))) }), _jsxs("div", { className: "studio-footer-actions", children: [canGenerate || (identity.data?.permissions ?? []).includes('copilot:creative:edit') ? (_jsx(Button, { onClick: () => retry.mutate(selected.id), children: selected.task_type === 'IMAGE_EDIT' ? '重新编辑' : '使用原参数重新生成' })) : null, selected.task_type === 'IMAGE_EDIT' && selected.results[0] ? (_jsx(Button, { onClick: () => navigate(`/image-editing?materialIds=${selected.results[0].material_id}`), children: "\u67E5\u770B\u7D20\u6750\u7248\u672C" })) : null, canGenerate ? (_jsx(Button, { onClick: () => archive.mutate(selected.id), children: "\u4ECE\u5386\u53F2\u79FB\u9664" })) : null] })] })) })] })] }));
}
