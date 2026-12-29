import { jsx as _jsx, jsxs as _jsxs, Fragment as _Fragment } from "react/jsx-runtime";
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Button, Empty, Input, Modal, Select, message } from 'antd';
import { Copy, Download, ImagePlay, Plus } from 'lucide-react';
import { useEffect, useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import { TERMINAL_ADS, confirmAdvertisingImages, createAdvertisingProject, exportAdvertisingProject, fetchAdvertisingOptions, generateAdvertisingPlan, getAdvertisingProduct, getAdvertisingProject, listAdvertisingProjects, patchAdvertisingPlan, retryAdvertisingImages, searchAdvertisingProducts, } from '@/api/advertising';
import { TERMINAL_CREATIVE } from '@/api/creative';
import { downloadMaterialFile, fetchMaterialBlob, listMaterials } from '@/api/materials';
import { getCurrentIdentity } from '@/api/proposals';
import { useCopilotStore } from '@/store';
const STATUS_LABEL = {
    DRAFT: '草稿',
    PLANNING: '正在生成文案',
    PLAN_READY: '方案待确认',
    IMAGE_GENERATING: '图片生成中',
    COMPLETED: '已完成',
    PARTIAL_SUCCESS: '部分成功',
    FAILED: '失败',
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
function copyText(value) {
    void navigator.clipboard.writeText(value);
    message.success('已复制');
}
export default function AdsPage() {
    const tenantId = useCopilotStore((s) => s.tenantId);
    const queryClient = useQueryClient();
    const identity = useQuery({
        queryKey: ['tenant', tenantId, 'copilot-current-identity'],
        queryFn: ({ signal }) => getCurrentIdentity(signal),
        enabled: tenantId != null,
    });
    const permissions = identity.data?.permissions ?? [];
    const canRead = permissions.includes('copilot:advertising:read');
    const canCreate = permissions.includes('copilot:advertising:create');
    const canUpdate = permissions.includes('copilot:advertising:update');
    const canProduct = permissions.includes('product:read');
    const canGenerate = permissions.includes('copilot:creative:generate');
    const canEdit = permissions.includes('copilot:creative:edit');
    const key = ['tenant', tenantId, 'advertising'];
    const options = useQuery({
        queryKey: [...key, 'options'],
        queryFn: ({ signal }) => fetchAdvertisingOptions(signal),
        enabled: tenantId != null && canRead,
    });
    const [sourceType, setSourceType] = useState('MANUAL');
    const [productId, setProductId] = useState(null);
    const [skuId, setSkuId] = useState(null);
    const [productName, setProductName] = useState('');
    const [description, setDescription] = useState('');
    const [sellingPoints, setSellingPoints] = useState('');
    const [audience, setAudience] = useState('');
    const [platform, setPlatform] = useState('CUSTOM');
    const [market, setMarket] = useState('US');
    const [language, setLanguage] = useState('en');
    const [style, setStyle] = useState('lifestyle');
    const [form, setForm] = useState('product_ad');
    const [extra, setExtra] = useState('');
    const [ratio, setRatio] = useState('1:1');
    const [count, setCount] = useState(1);
    const [sourceIds, setSourceIds] = useState([]);
    const [activeId, setActiveId] = useState(null);
    const [pickerOpen, setPickerOpen] = useState(false);
    const [erpOpen, setErpOpen] = useState(false);
    const [erpQuery, setErpQuery] = useState('');
    const [refreshProduct, setRefreshProduct] = useState(false);
    const recent = useQuery({
        queryKey: [...key, 'list'],
        queryFn: ({ signal }) => listAdvertisingProjects({ page: 1, page_size: 12 }, signal),
        enabled: tenantId != null && canRead,
    });
    const active = useQuery({
        queryKey: [...key, 'project', activeId],
        queryFn: ({ signal }) => getAdvertisingProject(activeId, signal),
        enabled: tenantId != null && canRead && activeId != null,
        refetchInterval: (query) => {
            const status = query.state.data?.status;
            const taskStatus = query.state.data?.current_revision?.creative_task?.status;
            if (status && TERMINAL_ADS.has(status) && (!taskStatus || TERMINAL_CREATIVE.has(taskStatus)))
                return false;
            if (status === 'IMAGE_GENERATING' || (taskStatus && !TERMINAL_CREATIVE.has(taskStatus)))
                return 2500;
            return false;
        },
    });
    const picker = useQuery({
        queryKey: [...key, 'materials'],
        queryFn: ({ signal }) => listMaterials(signal, { page: 1, page_size: 24 }),
        enabled: pickerOpen && tenantId != null,
    });
    const erp = useQuery({
        queryKey: [...key, 'erp', erpQuery],
        queryFn: ({ signal }) => searchAdvertisingProducts({ q: erpQuery, page: 1, page_size: 20 }, signal),
        enabled: erpOpen && tenantId != null && canProduct,
    });
    const productDetail = useQuery({
        queryKey: [...key, 'erp-detail', productId],
        queryFn: ({ signal }) => getAdvertisingProduct(productId, signal),
        enabled: sourceType === 'ERP' && productId != null && canProduct,
    });
    const invalidate = () => void queryClient.invalidateQueries({ queryKey: key });
    const apply = (project) => {
        setActiveId(project.id);
        invalidate();
    };
    const create = useMutation({
        mutationFn: () => createAdvertisingProject({
            source_type: sourceType,
            erp_product_id: sourceType === 'ERP' ? productId : null,
            erp_sku_id: sourceType === 'ERP' ? skuId : null,
            product_name: productName,
            description,
            selling_points: sellingPoints,
            audience,
            platform,
            market,
            language,
            style,
            form,
            extra_requirements: extra,
            source_material_ids: sourceIds,
            image_ratio: ratio,
            image_n: count,
        }),
        onSuccess: apply,
        onError: (error) => message.error(error.message),
    });
    const plan = useMutation({
        mutationFn: (id) => generateAdvertisingPlan(id, { source_material_ids: sourceIds, refresh_product: refreshProduct }),
        onSuccess: apply,
        onError: (error) => message.error(error.message),
    });
    const project = active.data;
    const revision = project?.current_revision;
    const patch = useMutation({
        mutationFn: (payload) => patchAdvertisingPlan(activeId, payload),
        onSuccess: apply,
        onError: (error) => message.error(error.message),
    });
    const confirm = useMutation({
        mutationFn: async () => {
            const current = revision?.source_material_ids ?? [];
            const same = current.length === sourceIds.length && current.every((id, index) => id === sourceIds[index]);
            if (!same || revision?.image_n !== count) {
                await patchAdvertisingPlan(activeId, { source_material_ids: sourceIds, image_n: count });
            }
            return confirmAdvertisingImages(activeId);
        },
        onSuccess: apply,
        onError: (error) => message.error(error.message),
    });
    const retryImage = useMutation({
        mutationFn: () => retryAdvertisingImages(activeId),
        onSuccess: apply,
        onError: (error) => message.error(error.message),
    });
    const [draftHeadline, setDraftHeadline] = useState('');
    const [draftBody, setDraftBody] = useState('');
    const [draftCta, setDraftCta] = useState('');
    const [draftPoints, setDraftPoints] = useState('');
    const [draftPrompt, setDraftPrompt] = useState('');
    useEffect(() => {
        if (!revision?.plan)
            return;
        setDraftHeadline(revision.plan.headline || '');
        setDraftBody(revision.plan.primary_text || '');
        setDraftCta(revision.plan.cta || '');
        setDraftPoints((revision.plan.selling_points || []).join('\n'));
        setDraftPrompt(revision.plan.image_prompt || '');
    }, [revision?.id, revision?.plan.headline, revision?.plan.primary_text, revision?.plan.cta, revision?.plan.image_prompt]);
    const task = revision?.creative_task;
    const snapshot = project?.product_snapshot ?? {};
    const skuOptions = useMemo(() => {
        const fromDetail = (productDetail.data?.skus ?? []);
        if (fromDetail.length)
            return fromDetail.filter((item) => item.id);
        const skus = (snapshot.sku ? [snapshot.sku] : []);
        return skus.filter((item) => item.id);
    }, [productDetail.data, snapshot]);
    useEffect(() => {
        if (!productDetail.data)
            return;
        setProductName(productDetail.data.name);
        setDescription(productDetail.data.description || '');
        if (skuId == null && productDetail.data.skus?.[0]?.id) {
            setSkuId(productDetail.data.skus[0].id);
        }
    }, [productDetail.data, skuId]);
    if (!canRead) {
        return (_jsx("div", { className: "nv-page-body grid place-items-center", children: _jsx(Empty, { description: "\u6CA1\u6709\u67E5\u770B\u5E7F\u544A\u521B\u4F5C\u7684\u6743\u9650" }) }));
    }
    return (_jsxs("div", { className: "studio", children: [_jsxs("aside", { className: "studio-pane studio-params copilot-scroll", children: [_jsxs("div", { className: "studio-title", children: [_jsx(ImagePlay, { size: 16 }), "\u5E7F\u544A\u521B\u4F5C"] }), _jsx("p", { className: "studio-hint", children: options.data?.note }), _jsx("label", { className: "studio-label", children: "\u5546\u54C1\u6765\u6E90" }), _jsx(Select, { value: sourceType, onChange: setSourceType, options: [
                            { value: 'MANUAL', label: '手动输入' },
                            { value: 'ERP', label: 'ERP 商品' },
                        ] }), sourceType === 'ERP' ? (_jsxs(_Fragment, { children: [canProduct ? (_jsx(Button, { onClick: () => setErpOpen(true), children: productId ? `商品 #${productId}` : '选择 ERP 商品' })) : (_jsx("p", { className: "studio-hint", children: "\u6CA1\u6709 product:read\uFF0C\u4E0D\u80FD\u8BFB\u53D6 ERP \u5546\u54C1\u3002\u53EF\u6539\u7528\u624B\u52A8\u8F93\u5165\u3002" })), skuOptions.length ? (_jsx(Select, { value: skuId ?? undefined, onChange: setSkuId, options: skuOptions.map((item) => ({
                                    value: item.id,
                                    label: item.sku_code || item.name || String(item.id),
                                })) })) : null, productDetail.data ? (_jsxs("p", { className: "studio-hint", children: [productDetail.data.brand_name || '无品牌', " \u00B7 ", productDetail.data.category_name || '未分类', productDetail.data.description ? ` · ${productDetail.data.description.slice(0, 80)}` : ''] })) : null, _jsxs("label", { className: "studio-label", children: [_jsx("input", { type: "checkbox", checked: refreshProduct, onChange: (event) => setRefreshProduct(event.target.checked) }), "\u751F\u6210\u65B9\u6848\u65F6\u91CD\u65B0\u8BFB\u53D6\u5F53\u524D ERP \u5546\u54C1\u8D44\u6599"] })] })) : (_jsxs(_Fragment, { children: [_jsx("label", { className: "studio-label", children: "\u5546\u54C1\u540D\u79F0" }), _jsx(Input, { value: productName, onChange: (event) => setProductName(event.target.value) }), _jsx("label", { className: "studio-label", children: "\u5546\u54C1\u63CF\u8FF0" }), _jsx(Input.TextArea, { value: description, onChange: (event) => setDescription(event.target.value), rows: 3 }), _jsx("label", { className: "studio-label", children: "\u5356\u70B9" }), _jsx(Input.TextArea, { value: sellingPoints, onChange: (event) => setSellingPoints(event.target.value), rows: 2 }), _jsx("label", { className: "studio-label", children: "\u76EE\u6807\u4EBA\u7FA4" }), _jsx(Input, { value: audience, onChange: (event) => setAudience(event.target.value) })] })), _jsx("label", { className: "studio-label", children: "\u5E73\u53F0\u9884\u8BBE" }), _jsx(Select, { value: platform, onChange: setPlatform, options: options.data?.platforms }), _jsx("label", { className: "studio-label", children: "\u5E02\u573A" }), _jsx(Select, { value: market, onChange: setMarket, options: options.data?.markets }), _jsx("label", { className: "studio-label", children: "\u8BED\u8A00" }), _jsx(Select, { value: language, onChange: setLanguage, options: options.data?.languages }), _jsx("label", { className: "studio-label", children: "\u98CE\u683C / \u5F62\u5F0F" }), _jsx(Select, { value: style, onChange: setStyle, options: options.data?.styles }), _jsx(Select, { value: form, onChange: setForm, options: options.data?.forms }), _jsx("label", { className: "studio-label", children: "\u8865\u5145\u8981\u6C42" }), _jsx(Input.TextArea, { value: extra, onChange: (event) => setExtra(event.target.value), rows: 2 }), _jsx("label", { className: "studio-label", children: "\u53C2\u8003\u56FE\uFF08\u53EF\u9009\uFF0C\u6709\u56FE\u8D70\u7F16\u8F91\uFF0C\u65E0\u56FE\u8D70\u6587\u751F\u56FE\uFF09" }), _jsx("div", { className: "studio-refs", children: sourceIds.map((id) => (_jsxs("div", { className: "studio-ref", children: [_jsx(ResultImage, { id: id, alt: `参考 ${id}` }), _jsx(Button, { size: "small", onClick: () => setSourceIds((current) => current.filter((item) => item !== id)), children: "\u79FB\u9664" })] }, id))) }), _jsx(Button, { icon: _jsx(Plus, { size: 14 }), onClick: () => setPickerOpen(true), disabled: sourceIds.length >= 4, children: "\u4ECE\u7D20\u6750\u5E93\u9009\u62E9" }), _jsx("label", { className: "studio-label", children: "\u6BD4\u4F8B / \u6570\u91CF" }), _jsx(Select, { value: ratio, onChange: setRatio, options: [
                            { value: '1:1', label: '1:1' },
                            { value: '16:9', label: '16:9' },
                            { value: '9:16', label: '9:16' },
                            { value: '4:3', label: '4:3' },
                            { value: '3:4', label: '3:4' },
                        ] }), _jsx(Select, { value: count, onChange: setCount, options: [1, 2, 3, 4].map((item) => ({ value: item, label: `${item} 张` })) }), canCreate ? (_jsx(Button, { type: "primary", block: true, loading: create.isPending, onClick: () => create.mutate(), children: "\u521B\u5EFA\u5E7F\u544A\u4F5C\u54C1" })) : (_jsx("p", { className: "studio-hint", children: "\u6CA1\u6709\u521B\u5EFA\u5E7F\u544A\u4F5C\u54C1\u7684\u6743\u9650" }))] }), _jsx("section", { className: "studio-stage copilot-scroll", children: !project ? (_jsx(Empty, { description: "\u5148\u586B\u5199\u5546\u54C1\u8D44\u6599\u5E76\u521B\u5EFA\u4F5C\u54C1\uFF0C\u518D\u751F\u6210\u6587\u6848\u3002\u786E\u8BA4\u540E\u624D\u4F1A\u8C03\u7528\u6536\u8D39\u751F\u56FE\u3002" })) : (_jsxs(_Fragment, { children: [_jsxs("div", { className: "studio-status", children: [_jsx("strong", { children: STATUS_LABEL[project.status] ?? project.status }), _jsx("span", { children: project.platform }), _jsx("span", { children: project.language })] }), project.status === 'PLANNING' || project.status === 'IMAGE_GENERATING' ? (_jsx("div", { className: "studio-bar", "aria-hidden": "true" })) : null, project.error_message ? _jsx("p", { className: "studio-error", children: project.error_message }) : null, _jsxs("p", { className: "studio-hint", children: ["\u5546\u54C1\u8D44\u6599\u5FEB\u7167\uFF1A", String(snapshot.product_name || '未命名'), " \u00B7 ", String(snapshot.source_type), " \u00B7", ' ', String(snapshot.brand_name || snapshot.category_name || ''), " \u00B7 ", String(snapshot.captured_at || '')] }), snapshot.description ? _jsxs("p", { className: "studio-hint", children: ["\u63CF\u8FF0\uFF1A", String(snapshot.description).slice(0, 180)] }) : null, revision?.plan.headline ? (_jsxs(_Fragment, { children: [_jsx("label", { className: "studio-label", children: "\u5356\u70B9" }), _jsx(Input.TextArea, { value: draftPoints, disabled: !canUpdate, onChange: (event) => setDraftPoints(event.target.value), rows: 3 }), _jsx("label", { className: "studio-label", children: "\u6807\u9898" }), _jsx(Input, { value: draftHeadline, disabled: !canUpdate, onChange: (event) => setDraftHeadline(event.target.value) }), _jsx("label", { className: "studio-label", children: "\u6B63\u6587" }), _jsx(Input.TextArea, { value: draftBody, disabled: !canUpdate, onChange: (event) => setDraftBody(event.target.value), rows: 4 }), _jsx("label", { className: "studio-label", children: "CTA" }), _jsx(Input, { value: draftCta, disabled: !canUpdate, onChange: (event) => setDraftCta(event.target.value) }), _jsx("label", { className: "studio-label", children: "\u56FE\u7247 Prompt" }), _jsx(Input.TextArea, { value: draftPrompt, disabled: !canUpdate, onChange: (event) => setDraftPrompt(event.target.value), rows: 3 }), canUpdate ? (_jsx(Button, { loading: patch.isPending, onClick: () => patch.mutate({
                                        headline: draftHeadline,
                                        primary_text: draftBody,
                                        cta: draftCta,
                                        image_prompt: draftPrompt,
                                        selling_points: draftPoints.split('\n').map((item) => item.trim()).filter(Boolean),
                                        source_material_ids: sourceIds,
                                        image_n: count,
                                    }), children: "\u4FDD\u5B58\u65B9\u6848\u4FEE\u6539" })) : null, (revision.warnings || []).map((item) => (_jsx("p", { className: "studio-hint", children: item }, item))), _jsxs("p", { className: "studio-hint", children: ["\u6587\u6848\u6A21\u578B\uFF1A", revision.llm_model || '未知', " \u00B7 Token\uFF1A", revision.llm_usage?.prompt_tokens != null || revision.llm_usage?.completion_tokens != null
                                            ? `${String(revision.llm_usage.prompt_tokens ?? '?')}/${String(revision.llm_usage.completion_tokens ?? '?')}`
                                            : '未知', ' · ', "\u56FE\u7247\u6A21\u578B\uFF1A", task?.model || '确认后才提交', " \u00B7 \u8D39\u7528\uFF1A\u672A\u77E5\uFF08\u65E0\u53EF\u9760\u8BA1\u8D39\u6570\u636E\u65F6\u4E0D\u4F30\u7B97\uFF09"] }), _jsxs("div", { className: "studio-footer-actions", children: [_jsx(Button, { icon: _jsx(Copy, { size: 14 }), onClick: () => copyText(revision.plan.headline), children: "\u590D\u5236\u6807\u9898" }), _jsx(Button, { icon: _jsx(Copy, { size: 14 }), onClick: () => copyText(`${revision.plan.headline}\n\n${revision.plan.primary_text}\n${revision.plan.cta}`), children: "\u590D\u5236\u6587\u6848" }), canCreate ? (_jsx(Button, { loading: plan.isPending, onClick: () => plan.mutate(project.id), children: "\u91CD\u65B0\u751F\u6210\u6587\u6848" })) : null, canCreate ? (_jsxs(Button, { type: "primary", loading: confirm.isPending, disabled: Boolean(revision.creative_task_id) || (!canGenerate && sourceIds.length === 0) || (!canEdit && sourceIds.length > 0), onClick: () => confirm.mutate(), children: ["\u786E\u8BA4\u5E76\u751F\u6210 ", revision.image_n, " \u5F20\u56FE\u7247"] })) : null] })] })) : canCreate ? (_jsx(Button, { type: "primary", loading: plan.isPending, onClick: () => plan.mutate(project.id), children: "\u751F\u6210\u5E7F\u544A\u65B9\u6848" })) : null, task?.results.length ? (_jsxs("div", { className: "studio-compare", children: [_jsx("article", { className: "studio-result", children: _jsxs("div", { className: "studio-result-actions", children: [_jsx("strong", { children: revision?.plan.headline }), _jsx("p", { children: revision?.plan.primary_text }), _jsx("p", { children: revision?.plan.cta }), _jsx("p", { className: "studio-hint", children: "\u6B64\u4E3A\u6587\u6848\u4E0E\u56FE\u7247\u7EC4\u5408\u9884\u89C8\uFF0C\u539F\u59CB\u56FE\u7247\u5E76\u672A\u5D4C\u5165\u6587\u5B57\u3002" })] }) }), task.results.map((item) => (_jsxs("article", { className: "studio-result", children: [_jsx(ResultImage, { id: item.material_id, alt: item.name || '广告图' }), _jsxs("div", { className: "studio-result-actions", children: [_jsx(Button, { size: "small", icon: _jsx(Download, { size: 12 }), onClick: () => void downloadMaterialFile(item.material_id, `${item.name || 'ad'}.png`), children: "\u4E0B\u8F7D" }), _jsx(Link, { to: "/materials", children: "\u67E5\u770B\u7D20\u6750" }), _jsx(Link, { to: `/image-editing?materialIds=${item.material_id}&from=ads`, children: "\u7EE7\u7EED\u7F16\u8F91" })] })] }, item.material_id)))] })) : null, revision?.creative_task_id && task?.status === 'FAILED' && canCreate ? (_jsx(Button, { loading: retryImage.isPending, onClick: () => retryImage.mutate(), children: "\u4EC5\u91CD\u8BD5\u56FE\u7247" })) : null, _jsx("div", { className: "studio-footer-actions", children: _jsx(Button, { icon: _jsx(Download, { size: 14 }), onClick: () => void exportAdvertisingProject(project.id), children: "\u5BFC\u51FA\u6587\u6848\u548C\u56FE\u7247" }) })] })) }), _jsxs("aside", { className: "studio-pane studio-recent copilot-scroll", children: [_jsx("div", { className: "studio-title", children: "\u6700\u8FD1\u4F5C\u54C1" }), (recent.data?.items ?? []).length === 0 ? (_jsx(Empty, { description: "\u6682\u65E0\u5E7F\u544A\u4F5C\u54C1" })) : (recent.data?.items.map((item) => (_jsx("button", { type: "button", className: `studio-recent-item ${activeId === item.id ? 'active' : ''}`, onClick: () => setActiveId(item.id), children: _jsxs("div", { children: [_jsx("div", { className: "studio-recent-prompt", children: item.name }), _jsxs("div", { className: "studio-recent-meta", children: [STATUS_LABEL[item.status], " \u00B7 ", new Date(item.created_at).toLocaleString()] })] }) }, item.id)))), project?.revisions.length ? (_jsxs(_Fragment, { children: [_jsx("div", { className: "studio-title", children: "\u7248\u672C" }), project.revisions.map((item) => (_jsx("div", { className: "studio-recent-item", children: _jsxs("div", { children: [_jsxs("div", { className: "studio-recent-prompt", children: ["r", item.revision_index, " ", item.plan.headline || '未命名方案'] }), _jsxs("div", { className: "studio-recent-meta", children: [item.creative_task_id ? `任务 ${item.creative_task_id}` : '未生图', " \u00B7 ", item.plan_source] })] }) }, item.id)))] })) : null] }), _jsx(Modal, { title: "\u9009\u62E9\u7D20\u6750", open: pickerOpen, onCancel: () => setPickerOpen(false), footer: null, width: 640, children: _jsx("div", { className: "studio-results", children: (picker.data?.items ?? []).map((item) => (_jsxs("button", { type: "button", className: "studio-result", onClick: () => {
                            setSourceIds((current) => (current.includes(item.id) || current.length >= 4 ? current : [...current, item.id]));
                            setPickerOpen(false);
                        }, children: [_jsx(ResultImage, { id: item.id, alt: item.name }), _jsx("div", { className: "studio-result-actions", children: item.name })] }, item.id))) }) }), _jsxs(Modal, { title: "\u9009\u62E9 ERP \u5546\u54C1", open: erpOpen, onCancel: () => setErpOpen(false), footer: null, width: 640, children: [_jsx(Input.Search, { value: erpQuery, onChange: (event) => setErpQuery(event.target.value), placeholder: "\u641C\u7D22\u5546\u54C1\u540D\u79F0\u6216\u7F16\u7801" }), (erp.data?.items ?? []).map((item) => (_jsx("button", { type: "button", className: "history-row", onClick: () => {
                            setProductId(item.id);
                            setProductName(item.name);
                            setErpOpen(false);
                        }, children: _jsxs("div", { children: [_jsx("div", { children: item.name }), _jsxs("div", { className: "history-meta", children: [item.code, " \u00B7 ", item.brand_name || '无品牌', " \u00B7 ", item.category_name || '未分类'] })] }) }, item.id)))] })] }));
}
