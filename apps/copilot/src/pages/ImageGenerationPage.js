import { jsx as _jsx, jsxs as _jsxs, Fragment as _Fragment } from "react/jsx-runtime";
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Button, Empty, Input, Select, Switch, message } from 'antd';
import { Download, RotateCcw, Sparkles } from 'lucide-react';
import { useEffect, useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import { TERMINAL_CREATIVE, cancelGeneration, createGeneration, fetchCreativeModels, getGeneration, listGenerations, retryGeneration, } from '@/api/creative';
import { downloadMaterialFile, fetchMaterialBlob } from '@/api/materials';
import { getCurrentIdentity } from '@/api/proposals';
import { useCopilotStore } from '@/store';
const STATUS_LABEL = {
    PENDING: '排队中',
    SUBMITTING: '正在提交',
    RUNNING: '生成中',
    IMPORTING: '图片入库中',
    SUCCEEDED: '已完成',
    PARTIAL_SUCCESS: '部分成功',
    FAILED: '失败',
    CANCELLED: '已取消',
    SUBMISSION_UNKNOWN: '提交结果不确定',
};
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
function ResultImage({ id, alt }) {
    const tenantId = useCopilotStore((s) => s.tenantId);
    const query = useQuery({
        queryKey: ['tenant', tenantId, 'material-blob', id, 'preview'],
        queryFn: ({ signal }) => fetchMaterialBlob(id, 'preview', signal),
        staleTime: 5 * 60_000,
    });
    const url = useObjectUrl(query.data);
    if (query.isError)
        return _jsx("div", { className: "studio-missing", children: "\u6587\u4EF6\u7F3A\u5931" });
    if (!url)
        return _jsx("div", { className: "studio-missing", children: "\u52A0\u8F7D\u4E2D" });
    return _jsx("img", { src: url, alt: alt });
}
function newClientId() {
    return `ui-${crypto.randomUUID()}`;
}
async function openOriginal(id) {
    const blob = await fetchMaterialBlob(id, 'original');
    const url = URL.createObjectURL(blob);
    window.open(url, '_blank', 'noopener');
}
export default function ImageGenerationPage() {
    const tenantId = useCopilotStore((s) => s.tenantId);
    const queryClient = useQueryClient();
    const identity = useQuery({
        queryKey: ['tenant', tenantId, 'copilot-current-identity'],
        queryFn: ({ signal }) => getCurrentIdentity(signal),
        enabled: tenantId != null,
    });
    const permissions = identity.data?.permissions ?? [];
    const canRead = permissions.includes('copilot:creative:read');
    const canGenerate = permissions.includes('copilot:creative:generate');
    const key = ['tenant', tenantId, 'creative'];
    const models = useQuery({
        queryKey: [...key, 'models'],
        queryFn: ({ signal }) => fetchCreativeModels(signal),
        enabled: tenantId != null && canRead,
    });
    const [prompt, setPrompt] = useState('');
    const [negative, setNegative] = useState('');
    const [size, setSize] = useState('1280*1280');
    const [count, setCount] = useState(1);
    const [extend, setExtend] = useState(true);
    const [watermark, setWatermark] = useState(false);
    const [activeId, setActiveId] = useState(null);
    const recent = useQuery({
        queryKey: [...key, 'recent'],
        queryFn: ({ signal }) => listGenerations({ recent: true, page_size: 12 }, signal),
        enabled: tenantId != null && canRead,
        refetchInterval: (query) => query.state.data?.items.some((item) => !TERMINAL_CREATIVE.has(item.status)) ? 3000 : false,
    });
    const active = useQuery({
        queryKey: [...key, 'task', activeId],
        queryFn: ({ signal }) => getGeneration(activeId, signal),
        enabled: tenantId != null && canRead && activeId != null,
        refetchInterval: (query) => {
            const status = query.state.data?.status;
            if (!status || TERMINAL_CREATIVE.has(status))
                return false;
            return 2000;
        },
    });
    const sizes = models.data?.sizes ?? [{ ratio: '1:1', size: '1280*1280' }];
    const ratio = useMemo(() => sizes.find((item) => item.size === size)?.ratio ?? '自定义', [size, sizes]);
    const applyTask = (task) => {
        setActiveId(task.id);
        setPrompt(task.prompt);
        setNegative(task.negative_prompt);
        setSize(task.parameters.size || '1280*1280');
        setCount(task.parameters.n || 1);
        setExtend(task.parameters.prompt_extend !== false);
        setWatermark(Boolean(task.parameters.watermark));
    };
    const create = useMutation({
        mutationFn: () => createGeneration({
            prompt,
            negative_prompt: negative,
            size,
            ratio,
            n: count,
            prompt_extend: extend,
            watermark,
            client_request_id: newClientId(),
        }),
        onSuccess: (task) => {
            applyTask(task);
            void queryClient.invalidateQueries({ queryKey: key });
        },
        onError: (error) => message.error(error.message),
    });
    const retry = useMutation({
        mutationFn: retryGeneration,
        onSuccess: (task) => {
            applyTask(task);
            void queryClient.invalidateQueries({ queryKey: key });
        },
        onError: (error) => message.error(error.message),
    });
    const cancel = useMutation({
        mutationFn: cancelGeneration,
        onSuccess: () => void queryClient.invalidateQueries({ queryKey: key }),
        onError: (error) => message.error(error.message),
    });
    const task = active.data;
    const busy = Boolean(task && !TERMINAL_CREATIVE.has(task.status));
    if (!canRead) {
        return (_jsx("div", { className: "nv-page-body grid place-items-center", children: _jsx(Empty, { description: "\u6CA1\u6709\u67E5\u770B\u521B\u4F5C\u4EFB\u52A1\u7684\u6743\u9650" }) }));
    }
    return (_jsxs("div", { className: "studio", children: [_jsxs("aside", { className: "studio-pane studio-params copilot-scroll", children: [_jsxs("div", { className: "studio-title", children: [_jsx(Sparkles, { size: 16 }), "\u56FE\u7247\u751F\u6210"] }), _jsx("label", { className: "studio-label", children: "\u6A21\u578B" }), _jsx(Input, { value: models.data?.model ?? 'wan2.6-t2i', disabled: true }), _jsx("label", { className: "studio-label", children: "\u6B63\u5411\u63D0\u793A\u8BCD" }), _jsx(Input.TextArea, { value: prompt, onChange: (event) => setPrompt(event.target.value), rows: 6, maxLength: models.data?.prompt_max ?? 2100, placeholder: "\u63CF\u8FF0\u4E3B\u4F53\u3001\u573A\u666F\u3001\u6784\u56FE\u548C\u98CE\u683C" }), _jsx("label", { className: "studio-label", children: "\u53CD\u5411\u63D0\u793A\u8BCD" }), _jsx(Input.TextArea, { value: negative, onChange: (event) => setNegative(event.target.value), rows: 3, maxLength: models.data?.negative_prompt_max ?? 500, placeholder: "\u4E0D\u5E0C\u671B\u51FA\u73B0\u7684\u5185\u5BB9" }), _jsx("label", { className: "studio-label", children: "\u5C3A\u5BF8" }), _jsx(Select, { value: size, onChange: setSize, options: sizes.map((item) => ({
                            value: item.size,
                            label: `${item.ratio} · ${item.size}`,
                        })) }), _jsx("label", { className: "studio-label", children: "\u6570\u91CF" }), _jsx(Select, { value: count, onChange: setCount, options: [1, 2, 3, 4].map((item) => ({ value: item, label: `${item} 张` })) }), _jsxs("div", { className: "studio-switch", children: [_jsx("span", { children: "Prompt \u81EA\u52A8\u6269\u5C55" }), _jsx(Switch, { size: "small", checked: extend, onChange: setExtend })] }), _jsxs("div", { className: "studio-switch", children: [_jsx("span", { children: "\u53F3\u4E0B\u89D2\u6C34\u5370" }), _jsx(Switch, { size: "small", checked: watermark, onChange: setWatermark })] }), !models.data?.api_key_configured ? (_jsx("p", { className: "studio-hint", children: "\u672A\u914D\u7F6E\u56FE\u50CF\u5BC6\u94A5\uFF0C\u65E0\u6CD5\u53D1\u8D77\u771F\u5B9E\u751F\u56FE\u3002" })) : (_jsx("p", { className: "studio-hint", children: "\u6309\u5F20\u8BA1\u8D39\u3002\u5173\u95ED\u9875\u9762\u4E0D\u4F1A\u4E2D\u65AD\u540E\u53F0\u4EFB\u52A1\u3002" })), canGenerate ? (_jsx(Button, { type: "primary", block: true, loading: create.isPending, disabled: !models.data?.api_key_configured, onClick: () => create.mutate(), children: "\u5F00\u59CB\u751F\u6210" })) : (_jsx("p", { className: "studio-hint", children: "\u6CA1\u6709\u751F\u56FE\u6743\u9650" }))] }), _jsx("section", { className: "studio-stage", children: !task ? (_jsx(Empty, { description: "\u586B\u5199\u63D0\u793A\u8BCD\u540E\u5F00\u59CB\u751F\u6210\u3002\u6CA1\u6709\u865A\u5047\u8FDB\u5EA6\u6761\u3002" })) : (_jsxs(_Fragment, { children: [_jsxs("div", { className: "studio-status", children: [_jsx("strong", { children: STATUS_LABEL[task.status] ?? task.status }), _jsx("span", { children: task.model }), task.duration_ms != null ? _jsxs("span", { children: [Math.round(task.duration_ms / 1000), "s"] }) : null] }), busy ? _jsx("div", { className: "studio-bar", "aria-hidden": "true" }) : null, task.error_message ? _jsx("p", { className: "studio-error", children: task.error_message }) : null, task.results.length ? (_jsx("div", { className: "studio-results", children: task.results.map((item) => (_jsxs("article", { className: "studio-result", children: [_jsx(ResultImage, { id: item.material_id, alt: item.name || task.prompt }), _jsxs("div", { className: "studio-result-actions", children: [_jsx(Button, { size: "small", onClick: () => void openOriginal(item.material_id), children: "\u539F\u56FE\u9884\u89C8" }), _jsx(Button, { size: "small", icon: _jsx(Download, { size: 12 }), onClick: () => void downloadMaterialFile(item.material_id, `${item.name || 'image'}.png`), children: "\u4E0B\u8F7D" }), _jsx(Link, { to: "/materials", children: "\u67E5\u770B\u7D20\u6750" }), _jsx(Link, { to: `/image-editing?materialIds=${item.material_id}&from=generation`, children: "\u7EE7\u7EED\u7F16\u8F91" })] })] }, item.material_id))) })) : !busy && task.status !== 'FAILED' ? (_jsx(Empty, { description: "\u8FD8\u6CA1\u6709\u5165\u5E93\u7684\u56FE\u7247" })) : null, _jsxs("div", { className: "studio-footer-actions", children: [canGenerate ? (_jsx(Button, { icon: _jsx(RotateCcw, { size: 14 }), onClick: () => retry.mutate(task.id), children: "\u4F7F\u7528\u76F8\u540C\u53C2\u6570\u91CD\u65B0\u751F\u6210" })) : null, canGenerate && (task.status === 'PENDING' || task.status === 'SUBMISSION_UNKNOWN') ? (_jsx(Button, { onClick: () => cancel.mutate(task.id), children: "\u53D6\u6D88" })) : null] })] })) }), _jsxs("aside", { className: "studio-pane studio-recent copilot-scroll", children: [_jsx("div", { className: "studio-title", children: "\u8FD1\u671F\u4EFB\u52A1" }), (recent.data?.items ?? []).length === 0 ? (_jsx(Empty, { description: "\u6682\u65E0\u4EFB\u52A1" })) : (recent.data?.items.map((item) => (_jsxs("button", { type: "button", className: `studio-recent-item ${activeId === item.id ? 'active' : ''}`, onClick: () => applyTask(item), children: [_jsx("div", { className: "studio-recent-thumb", children: item.results[0] ? (_jsx(ResultImage, { id: item.results[0].material_id, alt: item.prompt })) : (_jsx("span", { children: STATUS_LABEL[item.status] })) }), _jsxs("div", { children: [_jsx("div", { className: "studio-recent-prompt", children: item.prompt }), _jsxs("div", { className: "studio-recent-meta", children: [STATUS_LABEL[item.status], " \u00B7 ", new Date(item.created_at).toLocaleString()] })] })] }, item.id))))] })] }));
}
