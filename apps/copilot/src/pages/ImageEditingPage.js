import { jsx as _jsx, jsxs as _jsxs, Fragment as _Fragment } from "react/jsx-runtime";
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Button, Empty, Input, Modal, Select, Switch, message } from 'antd';
import { Download, PencilRuler, Plus, RotateCcw, Upload } from 'lucide-react';
import { useEffect, useMemo, useRef, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { TERMINAL_CREATIVE, createEdit, fetchCreativeModels, fetchMaterialLineage, getGeneration, listGenerations, retryGeneration, } from '@/api/creative';
import { downloadMaterialFile, fetchMaterialBlob, listMaterials, uploadMaterial, } from '@/api/materials';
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
const TEMPLATES = [
    { key: 'background', label: '更换背景', prompt: '保留第一张图中的商品主体，将背景替换为干净的工作室场景' },
    { key: 'style', label: '风格转换', prompt: '保持商品结构不变，转换为高级感商业摄影风格' },
    { key: 'scene', label: '商品场景化', prompt: '把第一张图中的商品放入真实生活使用场景，光线自然' },
    { key: 'light', label: '光影调整', prompt: '保持构图，增强暖色柔和光影，突出商品质感' },
    { key: 'merge', label: '多图融合', prompt: '保留第一张图中的商品，参考第二张图的场景和氛围生成营销图' },
    { key: 'custom', label: '自定义编辑', prompt: '' },
];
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
function ResultImage({ id, alt, onOpen, }) {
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
    if (onOpen) {
        return (_jsx("button", { type: "button", className: "studio-zoom", onClick: () => onOpen(id), "aria-label": `放大${alt}`, children: _jsx("img", { src: url, alt: alt }) }));
    }
    return _jsx("img", { src: url, alt: alt });
}
async function openOriginal(id) {
    const blob = await fetchMaterialBlob(id, 'original');
    const url = URL.createObjectURL(blob);
    window.open(url, '_blank', 'noopener');
}
function newClientId() {
    return `ui-${crypto.randomUUID()}`;
}
export default function ImageEditingPage() {
    const tenantId = useCopilotStore((s) => s.tenantId);
    const queryClient = useQueryClient();
    const [params, setParams] = useSearchParams();
    const identity = useQuery({
        queryKey: ['tenant', tenantId, 'copilot-current-identity'],
        queryFn: ({ signal }) => getCurrentIdentity(signal),
        enabled: tenantId != null,
    });
    const permissions = identity.data?.permissions ?? [];
    const canRead = permissions.includes('copilot:creative:read');
    const canEdit = permissions.includes('copilot:creative:edit');
    const key = ['tenant', tenantId, 'creative-edit'];
    const models = useQuery({
        queryKey: [...key, 'models'],
        queryFn: ({ signal }) => fetchCreativeModels(signal),
        enabled: tenantId != null && canRead,
    });
    const initialIds = useMemo(() => (params.get('materialIds') || params.get('materialId') || '')
        .split(',')
        .map((item) => Number(item.trim()))
        .filter((item) => Number.isInteger(item) && item > 0), [params]);
    const [sourceIds, setSourceIds] = useState(initialIds);
    const [prompt, setPrompt] = useState(TEMPLATES[0].prompt);
    const [negative, setNegative] = useState('');
    const [size, setSize] = useState('1K');
    const [count, setCount] = useState(1);
    const [extend, setExtend] = useState(true);
    const [watermark, setWatermark] = useState(false);
    const [activeId, setActiveId] = useState(null);
    const [pickerOpen, setPickerOpen] = useState(false);
    const [compare, setCompare] = useState(true);
    const [zoomId, setZoomId] = useState(null);
    const fileRef = useRef(null);
    useEffect(() => {
        if (initialIds.length)
            setSourceIds(initialIds);
    }, [initialIds]);
    const picker = useQuery({
        queryKey: [...key, 'picker'],
        queryFn: ({ signal }) => listMaterials(signal, { page: 1, page_size: 24 }),
        enabled: pickerOpen && tenantId != null,
    });
    const recent = useQuery({
        queryKey: [...key, 'recent'],
        queryFn: ({ signal }) => listGenerations({ recent: true, page_size: 12, task_type: 'IMAGE_EDIT' }, signal),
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
    const primaryId = sourceIds[0];
    const lineage = useQuery({
        queryKey: [...key, 'lineage', primaryId],
        queryFn: ({ signal }) => fetchMaterialLineage(primaryId, signal),
        enabled: tenantId != null && canRead && primaryId != null,
    });
    const applyTask = (task) => {
        setActiveId(task.id);
        setPrompt(task.prompt);
        setNegative(task.negative_prompt);
        setSize(task.parameters.size || '1K');
        setCount(task.parameters.n || 1);
        setExtend(task.parameters.prompt_extend !== false);
        setWatermark(Boolean(task.parameters.watermark));
        const ids = (task.inputs ?? []).map((item) => item.material_id);
        if (ids.length)
            setSourceIds(ids);
    };
    const create = useMutation({
        mutationFn: () => createEdit({
            prompt,
            source_material_ids: sourceIds,
            negative_prompt: negative,
            size,
            n: count,
            prompt_extend: extend,
            watermark,
            client_request_id: newClientId(),
            entry_point: params.get('from') === 'materials'
                ? 'MATERIAL_EDIT'
                : params.get('from') === 'generation'
                    ? 'GENERATION_CONTINUE'
                    : 'IMAGE_EDIT_PAGE',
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
    const upload = useMutation({
        mutationFn: (file) => {
            const form = new FormData();
            form.append('file', file);
            return uploadMaterial(form);
        },
        onSuccess: (material) => {
            setSourceIds((current) => (current.length >= 4 ? current : [...current, material.id]));
            message.success('已上传并加入参考图');
        },
        onError: (error) => message.error(error.message),
    });
    const task = active.data;
    const busy = Boolean(task && !TERMINAL_CREATIVE.has(task.status));
    const editSizes = models.data?.edit_sizes ?? [
        { ratio: '1K', size: '1K' },
        { ratio: '2K', size: '2K' },
    ];
    if (!canRead) {
        return (_jsx("div", { className: "nv-page-body grid place-items-center", children: _jsx(Empty, { description: "\u6CA1\u6709\u67E5\u770B\u521B\u4F5C\u4EFB\u52A1\u7684\u6743\u9650" }) }));
    }
    const move = (index, delta) => {
        setSourceIds((current) => {
            const next = [...current];
            const target = index + delta;
            if (target < 0 || target >= next.length)
                return current;
            const [item] = next.splice(index, 1);
            next.splice(target, 0, item);
            return next;
        });
    };
    return (_jsxs("div", { className: "studio", children: [_jsxs("aside", { className: "studio-pane studio-params copilot-scroll", children: [_jsxs("div", { className: "studio-title", children: [_jsx(PencilRuler, { size: 16 }), "\u56FE\u7247\u7F16\u8F91"] }), _jsx("p", { className: "studio-hint", children: "\u5FEB\u6377\u6307\u4EE4\u53EA\u662F Prompt \u6A21\u677F\uFF0C\u4E0D\u4FDD\u8BC1\u7CBE\u786E\u5C40\u90E8\u4FEE\u6539\u3002" }), _jsx("div", { className: "studio-templates", children: TEMPLATES.map((item) => (_jsx(Button, { size: "small", onClick: () => item.prompt && setPrompt(item.prompt), children: item.label }, item.key))) }), _jsx("label", { className: "studio-label", children: "\u53C2\u8003\u56FE\uFF081\uFF5E4\uFF0C\u987A\u5E8F\u5373\u6A21\u578B\u8F93\u5165\u987A\u5E8F\uFF09" }), _jsx("div", { className: "studio-refs", children: sourceIds.map((id, index) => (_jsxs("div", { className: "studio-ref", children: [_jsx(ResultImage, { id: id, alt: `参考图 ${index + 1}` }), _jsxs("div", { className: "studio-ref-meta", children: [index === 0 ? '主图' : `参考 ${index + 1}`, _jsxs("div", { children: [_jsx(Button, { size: "small", onClick: () => move(index, -1), disabled: index === 0, children: "\u4E0A\u79FB" }), _jsx(Button, { size: "small", onClick: () => move(index, 1), disabled: index === sourceIds.length - 1, children: "\u4E0B\u79FB" }), _jsx(Button, { size: "small", onClick: () => setSourceIds((current) => current.filter((item) => item !== id)), children: "\u79FB\u9664" })] })] })] }, id))) }), _jsxs("div", { className: "studio-footer-actions", children: [_jsx(Button, { icon: _jsx(Plus, { size: 14 }), onClick: () => setPickerOpen(true), disabled: sourceIds.length >= 4, children: "\u4ECE\u7D20\u6750\u5E93\u9009\u62E9" }), _jsx(Button, { icon: _jsx(Upload, { size: 14 }), onClick: () => fileRef.current?.click(), disabled: sourceIds.length >= 4, children: "\u4E0A\u4F20" }), _jsx("input", { ref: fileRef, type: "file", accept: "image/png,image/jpeg,image/webp", hidden: true, onChange: (event) => {
                                    const file = event.target.files?.[0];
                                    if (file)
                                        upload.mutate(file);
                                    event.target.value = '';
                                } })] }), _jsx("label", { className: "studio-label", children: "\u7F16\u8F91\u6307\u4EE4" }), _jsx(Input.TextArea, { value: prompt, onChange: (event) => setPrompt(event.target.value), rows: 5, maxLength: models.data?.edit_prompt_max ?? 2000 }), _jsx("label", { className: "studio-label", children: "\u53CD\u5411\u63D0\u793A\u8BCD" }), _jsx(Input.TextArea, { value: negative, onChange: (event) => setNegative(event.target.value), rows: 2 }), _jsx("label", { className: "studio-label", children: "\u8F93\u51FA\u6863\u4F4D" }), _jsx(Select, { value: size, onChange: setSize, options: editSizes.map((item) => ({ value: item.size, label: item.ratio })) }), _jsx("label", { className: "studio-label", children: "\u6570\u91CF" }), _jsx(Select, { value: count, onChange: setCount, options: [1, 2, 3, 4].map((item) => ({ value: item, label: `${item} 张` })) }), _jsxs("div", { className: "studio-switch", children: [_jsx("span", { children: "Prompt \u81EA\u52A8\u6269\u5C55" }), _jsx(Switch, { size: "small", checked: extend, onChange: setExtend })] }), _jsxs("div", { className: "studio-switch", children: [_jsx("span", { children: "\u53F3\u4E0B\u89D2\u6C34\u5370" }), _jsx(Switch, { size: "small", checked: watermark, onChange: setWatermark })] }), _jsxs("div", { className: "studio-switch", children: [_jsx("span", { children: "\u539F\u56FE\u4E0E\u7ED3\u679C\u5BF9\u6BD4" }), _jsx(Switch, { size: "small", checked: compare, onChange: setCompare })] }), !models.data?.api_key_configured ? (_jsx("p", { className: "studio-hint", children: "\u672A\u914D\u7F6E\u56FE\u50CF\u5BC6\u94A5\uFF0C\u65E0\u6CD5\u53D1\u8D77\u771F\u5B9E\u7F16\u8F91\u3002" })) : (_jsx("p", { className: "studio-hint", children: "\u7ED3\u679C\u4F1A\u4FDD\u5B58\u4E3A\u65B0\u7D20\u6750\uFF0C\u4E0D\u8986\u76D6\u539F\u56FE\u3002\u9ED8\u8BA4 1 \u5F20\u4EE5\u63A7\u5236\u8D39\u7528\u3002" })), canEdit ? (_jsx(Button, { type: "primary", block: true, loading: create.isPending, disabled: !models.data?.api_key_configured || sourceIds.length === 0, onClick: () => create.mutate(), children: "\u5F00\u59CB\u7F16\u8F91" })) : (_jsx("p", { className: "studio-hint", children: "\u6CA1\u6709\u56FE\u7247\u7F16\u8F91\u6743\u9650" }))] }), _jsx("section", { className: "studio-stage", children: !task ? (_jsx(Empty, { description: "\u9009\u62E9\u53C2\u8003\u56FE\u5E76\u586B\u5199\u6307\u4EE4\u540E\u5F00\u59CB\u7F16\u8F91\u3002" })) : (_jsxs(_Fragment, { children: [_jsxs("div", { className: "studio-status", children: [_jsx("strong", { children: STATUS_LABEL[task.status] ?? task.status }), _jsx("span", { children: task.model }), task.duration_ms != null ? _jsxs("span", { children: [Math.round(task.duration_ms / 1000), "s"] }) : null] }), busy ? _jsx("div", { className: "studio-bar", "aria-hidden": "true" }) : null, task.error_message ? _jsx("p", { className: "studio-error", children: task.error_message }) : null, _jsxs("div", { className: compare ? 'studio-compare' : 'studio-results', children: [compare && (task.inputs ?? [])[0] ? (_jsxs("article", { className: "studio-result", children: [_jsx(ResultImage, { id: task.inputs[0].material_id, alt: "\u539F\u56FE", onOpen: setZoomId }), _jsxs("div", { className: "studio-result-actions", children: ["\u539F\u56FE", _jsx(Button, { size: "small", onClick: () => void openOriginal(task.inputs[0].material_id), children: "\u653E\u5927" })] })] })) : null, task.results.map((item) => (_jsxs("article", { className: "studio-result", children: [_jsx(ResultImage, { id: item.material_id, alt: item.name || task.prompt, onOpen: setZoomId }), _jsxs("div", { className: "studio-result-actions", children: [_jsx(Button, { size: "small", onClick: () => void openOriginal(item.material_id), children: "\u653E\u5927" }), _jsx(Button, { size: "small", icon: _jsx(Download, { size: 12 }), onClick: () => void downloadMaterialFile(item.material_id, `${item.name || 'edit'}.png`), children: "\u4E0B\u8F7D" }), _jsx(Link, { to: "/materials", children: "\u67E5\u770B\u7D20\u6750" }), _jsx(Button, { size: "small", onClick: () => {
                                                        setSourceIds([item.material_id]);
                                                        setParams({ materialIds: String(item.material_id) });
                                                        setActiveId(null);
                                                    }, children: "\u7EE7\u7EED\u7F16\u8F91" })] })] }, item.material_id)))] }), canEdit ? (_jsx("div", { className: "studio-footer-actions", children: _jsx(Button, { icon: _jsx(RotateCcw, { size: 14 }), onClick: () => retry.mutate(task.id), children: "\u4F7F\u7528\u76F8\u540C\u53C2\u6570\u91CD\u65B0\u7F16\u8F91" }) })) : null] })) }), _jsxs("aside", { className: "studio-pane studio-recent copilot-scroll", children: [_jsx("div", { className: "studio-title", children: "\u6700\u8FD1\u7F16\u8F91" }), (recent.data?.items ?? []).length === 0 ? (_jsx(Empty, { description: "\u6682\u65E0\u7F16\u8F91\u4EFB\u52A1" })) : (recent.data?.items.map((item) => (_jsxs("button", { type: "button", className: `studio-recent-item ${activeId === item.id ? 'active' : ''}`, onClick: () => applyTask(item), children: [_jsx("div", { className: "studio-recent-thumb", children: item.results[0] ? _jsx(ResultImage, { id: item.results[0].material_id, alt: item.prompt }) : _jsx("span", { children: STATUS_LABEL[item.status] }) }), _jsxs("div", { children: [_jsx("div", { className: "studio-recent-prompt", children: item.prompt }), _jsxs("div", { className: "studio-recent-meta", children: [STATUS_LABEL[item.status], " \u00B7 ", new Date(item.created_at).toLocaleString()] })] })] }, item.id)))), _jsx("div", { className: "studio-title", children: "\u6D3E\u751F\u7248\u672C" }), (lineage.data?.derivatives ?? []).length === 0 ? (_jsx(Empty, { description: "\u5F53\u524D\u4E3B\u56FE\u8FD8\u6CA1\u6709\u6D3E\u751F\u7248\u672C" })) : (lineage.data?.derivatives.map((item) => (_jsxs("button", { type: "button", className: "studio-recent-item", onClick: () => setSourceIds([item.material_id]), children: [_jsx("div", { className: "studio-recent-thumb", children: _jsx(ResultImage, { id: item.material_id, alt: item.prompt || '' }) }), _jsxs("div", { children: [_jsx("div", { className: "studio-recent-prompt", children: item.prompt }), _jsx("div", { className: "studio-recent-meta", children: item.status })] })] }, `${item.task_id}-${item.material_id}`))))] }), _jsx(Modal, { title: "\u56FE\u7247\u9884\u89C8", open: zoomId != null, onCancel: () => setZoomId(null), footer: null, width: 720, children: zoomId != null ? _jsx(ResultImage, { id: zoomId, alt: "\u653E\u5927\u9884\u89C8" }) : null }), _jsx(Modal, { title: "\u9009\u62E9\u7D20\u6750", open: pickerOpen, onCancel: () => setPickerOpen(false), footer: null, width: 640, children: _jsx("div", { className: "studio-results", children: (picker.data?.items ?? []).map((item) => (_jsxs("button", { type: "button", className: "studio-result", onClick: () => {
                            setSourceIds((current) => (current.includes(item.id) || current.length >= 4 ? current : [...current, item.id]));
                            setPickerOpen(false);
                        }, children: [_jsx(ResultImage, { id: item.id, alt: item.name }), _jsx("div", { className: "studio-result-actions", children: item.name })] }, item.id))) }) })] }));
}
