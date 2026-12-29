import { jsx as _jsx, jsxs as _jsxs } from "react/jsx-runtime";
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Button, Dropdown, Empty, Input, Modal, Pagination, Result, Select, Spin, Tag, Tooltip, message, } from 'antd';
import { Download, FolderPlus, Grid2x2, List, MoreHorizontal, Search, Star, Trash2, Upload, } from 'lucide-react';
import { useEffect, useMemo, useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { batchDownloadMaterials, batchMaterials, createMaterialFolder, deleteMaterial, deleteMaterialFolder, downloadMaterialFile, favoriteMaterial, fetchMaterialBlob, getMaterial, listMaterialNav, listMaterials, patchMaterial, purgeMaterial, restoreMaterial, uploadMaterial, } from '@/api/materials';
import { getCurrentIdentity } from '@/api/proposals';
import { useCopilotStore } from '@/store';
const SOURCE_LABEL = {
    UPLOAD: '上传',
    AI_GENERATED: 'AI 生成',
    AI_EDITED: 'AI 编辑',
    AGENT_GENERATED: 'Agent',
};
const TYPE_OPTIONS = [
    { value: 'image/png', label: 'PNG' },
    { value: 'image/jpeg', label: 'JPEG' },
    { value: 'image/webp', label: 'WebP' },
];
function formatSize(bytes) {
    if (bytes < 1024)
        return `${bytes} B`;
    if (bytes < 1024 * 1024)
        return `${(bytes / 1024).toFixed(1)} KB`;
    return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}
function fileTypeLabel(mime) {
    if (mime === 'image/jpeg')
        return 'JPEG';
    if (mime === 'image/webp')
        return 'WebP';
    return 'PNG';
}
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
function MaterialImage({ id, alt, kind, className, }) {
    const tenantId = useCopilotStore((s) => s.tenantId);
    const query = useQuery({
        queryKey: ['tenant', tenantId, 'material-blob', id, kind],
        queryFn: ({ signal }) => fetchMaterialBlob(id, kind, signal),
        staleTime: 5 * 60_000,
    });
    const url = useObjectUrl(query.data);
    if (query.isError)
        return _jsx("div", { className: "dam-thumb-missing", children: "\u6587\u4EF6\u7F3A\u5931" });
    if (!url)
        return _jsx("div", { className: "dam-thumb-skeleton", children: "\u52A0\u8F7D\u4E2D" });
    return _jsx("img", { src: url, alt: alt, className: className });
}
export default function MaterialsPage() {
    const tenantId = useCopilotStore((s) => s.tenantId);
    const navigate = useNavigate();
    const queryClient = useQueryClient();
    const fileRef = useRef(null);
    const [scope, setScope] = useState({ kind: 'all' });
    const [keyword, setKeyword] = useState('');
    const [mimeType, setMimeType] = useState();
    const [sourceType, setSourceType] = useState();
    const [tagId, setTagId] = useState();
    const [sort, setSort] = useState('created_at_desc');
    const [view, setView] = useState('grid');
    const [page, setPage] = useState(1);
    const [selectedId, setSelectedId] = useState(null);
    const [checked, setChecked] = useState([]);
    const [folderName, setFolderName] = useState('');
    const [folderOpen, setFolderOpen] = useState(false);
    const key = ['tenant', tenantId, 'materials'];
    const identity = useQuery({
        queryKey: ['tenant', tenantId, 'copilot-current-identity'],
        queryFn: ({ signal }) => getCurrentIdentity(signal),
        enabled: tenantId != null,
    });
    const permissions = identity.data?.permissions ?? [];
    const canRead = permissions.includes('copilot:material:read');
    const canUpload = permissions.includes('copilot:material:upload');
    const canUpdate = permissions.includes('copilot:material:update');
    const canDelete = permissions.includes('copilot:material:delete');
    const canCreative = permissions.includes('copilot:creative:read');
    const canEdit = permissions.includes('copilot:creative:edit');
    const listParams = useMemo(() => {
        const params = {
            page,
            page_size: view === 'grid' ? 24 : 20,
            q: keyword.trim() || undefined,
            mime_type: mimeType,
            source_type: sourceType,
            tag_id: tagId,
            sort,
            status: scope.kind === 'trash' ? 'DELETED' : 'ACTIVE',
            favorite_only: scope.kind === 'favorites',
            uncategorized: scope.kind === 'uncategorized',
            folder_id: scope.kind === 'folder' ? scope.id : undefined,
        };
        return params;
    }, [page, view, keyword, mimeType, sourceType, tagId, sort, scope]);
    const nav = useQuery({
        queryKey: [...key, 'nav'],
        queryFn: ({ signal }) => listMaterialNav(signal),
        enabled: tenantId != null && canRead,
    });
    const list = useQuery({
        queryKey: [...key, 'list', listParams],
        queryFn: ({ signal }) => listMaterials(signal, listParams),
        enabled: tenantId != null && canRead,
    });
    const items = list.data?.items ?? [];
    const detail = useQuery({
        queryKey: [...key, 'detail', selectedId],
        queryFn: ({ signal }) => getMaterial(selectedId, signal),
        enabled: tenantId != null && canRead && selectedId != null,
    });
    const selected = detail.data ?? items.find((item) => item.id === selectedId) ?? null;
    const refresh = () => {
        void queryClient.invalidateQueries({ queryKey: key });
    };
    const upload = useMutation({
        mutationFn: uploadMaterial,
        onSuccess: () => {
            message.success('上传完成');
            refresh();
        },
        onError: (error) => message.error(error.message),
    });
    const favorite = useMutation({
        mutationFn: ({ id, enabled }) => favoriteMaterial(id, enabled),
        onSuccess: refresh,
    });
    const remove = useMutation({
        mutationFn: deleteMaterial,
        onSuccess: () => {
            message.success('已移入回收站');
            setSelectedId(null);
            refresh();
        },
        onError: (error) => message.error(error.message),
    });
    const restore = useMutation({
        mutationFn: restoreMaterial,
        onSuccess: () => {
            message.success('已恢复');
            refresh();
        },
        onError: (error) => message.error(error.message),
    });
    const purge = useMutation({
        mutationFn: purgeMaterial,
        onSuccess: () => {
            message.success('已永久删除');
            setSelectedId(null);
            refresh();
        },
        onError: (error) => message.error(error.message),
    });
    const rename = useMutation({
        mutationFn: ({ id, name }) => patchMaterial(id, { name }),
        onSuccess: refresh,
    });
    const move = useMutation({
        mutationFn: ({ id, folder_id }) => patchMaterial(id, folder_id == null ? { clear_folder: true } : { folder_id }),
        onSuccess: refresh,
    });
    const saveTags = useMutation({
        mutationFn: ({ id, tags }) => patchMaterial(id, { tags }),
        onSuccess: refresh,
    });
    const createFolder = useMutation({
        mutationFn: createMaterialFolder,
        onSuccess: () => {
            setFolderOpen(false);
            setFolderName('');
            refresh();
        },
        onError: (error) => message.error(error.message),
    });
    const dropFolder = useMutation({
        mutationFn: deleteMaterialFolder,
        onSuccess: () => {
            setScope({ kind: 'all' });
            refresh();
        },
        onError: (error) => message.error(error.message),
    });
    const onFiles = (event) => {
        const files = Array.from(event.target.files ?? []);
        event.target.value = '';
        files.forEach((file) => {
            const form = new FormData();
            form.append('file', file);
            form.append('name', file.name.replace(/\.[^.]+$/, ''));
            if (scope.kind === 'folder')
                form.append('folder_id', String(scope.id));
            upload.mutate(form);
        });
    };
    const toggleChecked = (id, on) => {
        setChecked((current) => (on ? [...current, id] : current.filter((item) => item !== id)));
    };
    const runBatch = async (action, folderId) => {
        if (!checked.length)
            return;
        const result = await batchMaterials(action, checked, folderId);
        message.success(`已处理 ${result.affected} 项`);
        setChecked([]);
        refresh();
    };
    if (identity.isPending) {
        return (_jsx("div", { className: "flex h-full items-center justify-center", children: _jsx(Spin, {}) }));
    }
    if (!canRead) {
        return _jsx(Result, { status: "403", title: "\u65E0\u6743\u9650", subTitle: "\u5F53\u524D\u8EAB\u4EFD\u7F3A\u5C11 copilot:material:read" });
    }
    const folders = nav.data?.folders ?? [];
    const tags = nav.data?.tags ?? [];
    const inTrash = scope.kind === 'trash';
    return (_jsxs("div", { className: "dam-workbench", children: [_jsxs("div", { className: "dam-toolbar", children: [_jsx(Input, { allowClear: true, prefix: _jsx(Search, { size: 14 }), placeholder: "\u641C\u7D22\u7D20\u6750", value: keyword, onChange: (event) => {
                            setKeyword(event.target.value);
                            setPage(1);
                        }, style: { width: 220 } }), _jsx(Select, { allowClear: true, placeholder: "\u7C7B\u578B", options: TYPE_OPTIONS, value: mimeType, onChange: (value) => {
                            setMimeType(value);
                            setPage(1);
                        }, style: { width: 110 } }), _jsx(Select, { allowClear: true, placeholder: "\u6765\u6E90", options: Object.entries(SOURCE_LABEL).map(([value, label]) => ({ value, label })), value: sourceType, onChange: (value) => {
                            setSourceType(value);
                            setPage(1);
                        }, style: { width: 120 } }), _jsx(Select, { allowClear: true, placeholder: "\u6807\u7B7E", options: tags.map((item) => ({ value: item.id, label: item.name })), value: tagId, onChange: (value) => {
                            setTagId(value);
                            setPage(1);
                        }, style: { width: 120 } }), _jsx(Select, { value: sort, onChange: setSort, style: { width: 140 }, options: [
                            { value: 'created_at_desc', label: '最新上传' },
                            { value: 'created_at_asc', label: '最早上传' },
                            { value: 'name_asc', label: '名称 A-Z' },
                            { value: 'name_desc', label: '名称 Z-A' },
                            { value: 'size_desc', label: '文件从大到小' },
                        ] }), _jsx(Button, { icon: view === 'grid' ? _jsx(Grid2x2, { size: 14 }) : _jsx(List, { size: 14 }), onClick: () => setView((current) => (current === 'grid' ? 'list' : 'grid')), children: view === 'grid' ? '网格' : '列表' }), _jsxs("div", { className: "ml-auto flex gap-2", children: [canUpdate ? (_jsx(Button, { icon: _jsx(FolderPlus, { size: 14 }), onClick: () => setFolderOpen(true), children: "\u65B0\u5EFA\u5206\u7C7B" })) : null, canUpload ? (_jsx(Button, { type: "primary", icon: _jsx(Upload, { size: 14 }), loading: upload.isPending, onClick: () => fileRef.current?.click(), children: "\u4E0A\u4F20\u7D20\u6750" })) : null] }), _jsx("input", { ref: fileRef, type: "file", accept: "image/png,image/jpeg,image/webp", multiple: true, hidden: true, onChange: onFiles })] }), _jsxs("div", { className: `dam-body ${selected ? 'has-detail' : ''}`, children: [_jsxs("aside", { className: "dam-rail copilot-scroll", children: [_jsxs("button", { type: "button", className: `dam-rail-item ${scope.kind === 'all' ? 'active' : ''}`, onClick: () => { setScope({ kind: 'all' }); setPage(1); }, children: [_jsx("span", { children: "\u5168\u90E8\u7D20\u6750" }), _jsx("span", { children: nav.data?.total_active ?? 0 })] }), _jsxs("button", { type: "button", className: `dam-rail-item ${scope.kind === 'favorites' ? 'active' : ''}`, onClick: () => { setScope({ kind: 'favorites' }); setPage(1); }, children: [_jsx("span", { children: "\u6211\u7684\u6536\u85CF" }), _jsx("span", { children: nav.data?.favorite_count ?? 0 })] }), _jsxs("button", { type: "button", className: `dam-rail-item ${scope.kind === 'trash' ? 'active' : ''}`, onClick: () => { setScope({ kind: 'trash' }); setPage(1); }, children: [_jsx("span", { children: "\u56DE\u6536\u7AD9" }), _jsx("span", { children: nav.data?.total_deleted ?? 0 })] }), _jsx("div", { className: "dam-rail-label", children: "\u7D20\u6750\u5206\u7C7B" }), _jsx("button", { type: "button", className: `dam-folder-item ${scope.kind === 'uncategorized' ? 'active' : ''}`, onClick: () => { setScope({ kind: 'uncategorized' }); setPage(1); }, children: "\u672A\u5206\u7C7B" }), folders.map((folder) => (_jsxs("div", { className: "flex items-center", children: [_jsxs("button", { type: "button", className: `dam-folder-item ${scope.kind === 'folder' && scope.id === folder.id ? 'active' : ''}`, onClick: () => { setScope({ kind: 'folder', id: folder.id }); setPage(1); }, children: [_jsx("span", { className: "truncate", children: folder.name }), _jsx("span", { children: folder.material_count })] }), canDelete ? (_jsx("button", { type: "button", className: "dam-icon-btn", title: "\u5220\u9664\u5206\u7C7B", onClick: () => Modal.confirm({
                                            title: '删除分类？',
                                            content: '素材会回到未分类，不会删除文件。',
                                            onOk: () => dropFolder.mutateAsync(folder.id),
                                        }), children: _jsx(Trash2, { size: 12 }) })) : null] }, folder.id)))] }), _jsxs("section", { className: "dam-main", children: [list.isPending ? (_jsx("div", { className: "grid place-items-center h-full", children: _jsx(Spin, {}) })) : list.isError ? (_jsx("div", { className: "grid place-items-center h-full", children: _jsx(Empty, { description: list.error instanceof Error ? list.error.message : '加载失败' }) })) : items.length === 0 ? (_jsx("div", { className: "grid place-items-center h-full", children: _jsx(Empty, { description: inTrash ? '回收站为空' : '还没有素材，上传一张 PNG / JPEG / WebP' }) })) : view === 'grid' ? (_jsx("div", { className: "dam-grid copilot-scroll min-h-0 flex-1 overflow-auto", children: items.map((item) => (_jsxs("article", { className: `dam-card ${selectedId === item.id || checked.includes(item.id) ? 'selected' : ''}`, onClick: () => setSelectedId(item.id), children: [_jsxs("div", { className: "dam-card-thumb", children: [_jsx("label", { className: "dam-check", onClick: (event) => event.stopPropagation(), children: _jsx("input", { type: "checkbox", checked: checked.includes(item.id), onChange: (event) => toggleChecked(item.id, event.target.checked) }) }), _jsx(MaterialImage, { id: item.id, alt: item.name, kind: "preview" }), _jsxs("div", { className: "dam-card-actions", onClick: (event) => event.stopPropagation(), children: [_jsx(Tooltip, { title: item.is_favorite ? '取消收藏' : '收藏', children: _jsx("button", { type: "button", className: "dam-icon-btn", onClick: () => favorite.mutate({ id: item.id, enabled: !item.is_favorite }), children: _jsx(Star, { size: 14, fill: item.is_favorite ? 'currentColor' : 'none' }) }) }), _jsx(Tooltip, { title: "\u4E0B\u8F7D", children: _jsx("button", { type: "button", className: "dam-icon-btn", onClick: () => void downloadMaterialFile(item.id, item.original_filename), children: _jsx(Download, { size: 14 }) }) })] })] }), _jsxs("div", { className: "dam-card-meta", children: [_jsx("div", { className: "dam-card-name", children: item.name }), _jsxs("div", { className: "dam-card-sub", children: [fileTypeLabel(item.mime_type), " \u00B7 ", formatSize(item.file_size), " \u00B7 ", SOURCE_LABEL[item.source_type] ?? item.source_type] })] })] }, item.id))) })) : (_jsx("div", { className: "dam-list copilot-scroll min-h-0 flex-1", children: items.map((item) => (_jsxs("div", { className: `dam-list-row ${selectedId === item.id ? 'selected' : ''}`, onClick: () => setSelectedId(item.id), children: [_jsx("input", { type: "checkbox", checked: checked.includes(item.id), onChange: (event) => toggleChecked(item.id, event.target.checked), onClick: (event) => event.stopPropagation() }), _jsx("div", { className: "dam-list-thumb", children: _jsx(MaterialImage, { id: item.id, alt: item.name, kind: "preview" }) }), _jsxs("div", { className: "min-w-0", children: [_jsx("div", { className: "dam-card-name", children: item.name }), _jsx("div", { className: "dam-card-sub", children: item.original_filename })] }), _jsx("span", { children: fileTypeLabel(item.mime_type) }), _jsx("span", { children: formatSize(item.file_size) }), _jsx("span", { className: "dam-source", children: SOURCE_LABEL[item.source_type] ?? item.source_type }), _jsx("span", { className: "text-xs text-[color:var(--nv-text-secondary)]", children: new Date(item.created_at).toLocaleString() })] }, item.id))) })), _jsxs("div", { className: "flex items-center justify-between px-4 py-2", children: [_jsx(Pagination, { size: "small", current: page, pageSize: listParams.page_size, total: list.data?.total ?? 0, onChange: setPage, showSizeChanger: false }), checked.length ? (_jsxs("div", { className: "dam-bulk", children: [_jsxs("span", { children: ["\u5DF2\u9009 ", checked.length, " \u9879"] }), _jsx(Button, { size: "small", onClick: () => void batchDownloadMaterials(checked), children: "\u6279\u91CF\u4E0B\u8F7D" }), canUpdate && !inTrash ? (_jsx(Select, { size: "small", placeholder: "\u79FB\u52A8\u5230\u5206\u7C7B", style: { width: 140 }, options: [{ value: 0, label: '未分类' }, ...folders.map((item) => ({ value: item.id, label: item.name }))], onChange: (value) => void runBatch('move', value === 0 ? null : Number(value)) })) : null, canDelete && !inTrash ? (_jsx(Button, { size: "small", danger: true, onClick: () => void runBatch('delete'), children: "\u6279\u91CF\u5220\u9664" })) : null, canUpdate && inTrash ? (_jsx(Button, { size: "small", onClick: () => void runBatch('restore'), children: "\u6279\u91CF\u6062\u590D" })) : null, canDelete && inTrash ? (_jsx(Button, { size: "small", danger: true, onClick: () => void runBatch('purge'), children: "\u6279\u91CF\u6C38\u4E45\u5220\u9664" })) : null, _jsx(Button, { size: "small", onClick: () => setChecked([]), children: "\u53D6\u6D88\u9009\u62E9" })] })) : null] })] }), selected ? (_jsxs("aside", { className: "dam-detail copilot-scroll", children: [_jsx("div", { className: "dam-detail-preview", children: _jsx(MaterialImage, { id: selected.id, alt: selected.name, kind: "original" }) }), _jsx(Input, { className: "mt-3", defaultValue: selected.name, disabled: !canUpdate || inTrash, onBlur: (event) => {
                                    const name = event.target.value.trim();
                                    if (name && name !== selected.name)
                                        rename.mutate({ id: selected.id, name });
                                } }, selected.id), _jsxs("dl", { className: "mt-3 grid grid-cols-[84px_1fr] gap-y-2 text-xs text-[color:var(--nv-text-secondary)]", children: [_jsx("dt", { children: "\u5C3A\u5BF8" }), _jsxs("dd", { className: "m-0 text-[color:var(--nv-text-primary)]", children: [selected.width, " \u00D7 ", selected.height] }), _jsx("dt", { children: "\u5927\u5C0F" }), _jsx("dd", { className: "m-0 text-[color:var(--nv-text-primary)]", children: formatSize(selected.file_size) }), _jsx("dt", { children: "\u7C7B\u578B" }), _jsx("dd", { className: "m-0 text-[color:var(--nv-text-primary)]", children: selected.mime_type }), _jsx("dt", { children: "\u6765\u6E90" }), _jsx("dd", { className: "m-0", children: _jsx("span", { className: "dam-source", children: SOURCE_LABEL[selected.source_type] ?? selected.source_type }) }), _jsx("dt", { children: "\u521B\u5EFA\u8005" }), _jsxs("dd", { className: "m-0 text-[color:var(--nv-text-primary)]", children: ["\u7528\u6237 #", selected.created_by] }), _jsx("dt", { children: "\u521B\u5EFA\u65F6\u95F4" }), _jsx("dd", { className: "m-0 text-[color:var(--nv-text-primary)]", children: new Date(selected.created_at).toLocaleString() }), _jsx("dt", { children: "\u6458\u8981" }), _jsx("dd", { className: "m-0 break-all text-[color:var(--nv-text-primary)]", children: selected.checksum }), _jsx("dt", { children: "\u6587\u4EF6" }), _jsx("dd", { className: "m-0", children: selected.file_available === false ? '底层文件缺失' : '可访问' })] }), canUpdate && !inTrash ? (_jsx(Select, { className: "mt-3 w-full", value: selected.folder_id ?? 0, options: [{ value: 0, label: '未分类' }, ...folders.map((item) => ({ value: item.id, label: item.name }))], onChange: (value) => move.mutate({ id: selected.id, folder_id: value === 0 ? null : Number(value) }) })) : (_jsxs("div", { className: "mt-3 text-xs text-[color:var(--nv-text-secondary)]", children: ["\u5206\u7C7B\uFF1A", selected.folder_name ?? '未分类'] })), _jsx("div", { className: "mt-3", children: selected.tags.map((tag) => (_jsx(Tag, { children: tag.name }, tag.id))) }), canUpdate && !inTrash ? (_jsx(Input, { className: "mt-2", placeholder: "\u56DE\u8F66\u6DFB\u52A0\u6807\u7B7E\uFF0C\u9017\u53F7\u5206\u9694", onPressEnter: (event) => {
                                    const value = event.target.value;
                                    const next = [...selected.tags.map((item) => item.name), ...value.split(',').map((item) => item.trim())].filter(Boolean);
                                    saveTags.mutate({ id: selected.id, tags: next });
                                    event.target.value = '';
                                } })) : null, _jsxs("div", { className: "mt-4 flex flex-wrap gap-2", children: [_jsx(Button, { icon: _jsx(Star, { size: 14 }), onClick: () => favorite.mutate({ id: selected.id, enabled: !selected.is_favorite }), children: selected.is_favorite ? '取消收藏' : '收藏' }), _jsx(Button, { icon: _jsx(Download, { size: 14 }), onClick: () => void downloadMaterialFile(selected.id, selected.original_filename), children: "\u4E0B\u8F7D" }), canEdit && !inTrash ? (_jsx(Button, { onClick: () => navigate(`/image-editing?materialIds=${selected.id}&from=materials`), children: "AI \u7F16\u8F91" })) : null, canCreative ? (_jsx(Button, { onClick: () => navigate(`/image-editing?materialIds=${selected.id}`), children: "\u67E5\u770B\u6D3E\u751F\u7248\u672C" })) : null, canDelete && !inTrash ? (_jsx(Button, { danger: true, icon: _jsx(Trash2, { size: 14 }), onClick: () => remove.mutate(selected.id), children: "\u5220\u9664" })) : null, canUpdate && inTrash ? _jsx(Button, { onClick: () => restore.mutate(selected.id), children: "\u6062\u590D" }) : null, canDelete && inTrash ? (_jsx(Button, { danger: true, onClick: () => purge.mutate(selected.id), children: "\u6C38\u4E45\u5220\u9664" })) : null, _jsx(Dropdown, { menu: {
                                            items: [
                                                { key: 'close', label: '关闭详情', onClick: () => setSelectedId(null) },
                                            ],
                                        }, children: _jsx(Button, { icon: _jsx(MoreHorizontal, { size: 14 }) }) })] })] })) : null] }), _jsx(Modal, { title: "\u65B0\u5EFA\u5206\u7C7B", open: folderOpen, onCancel: () => setFolderOpen(false), onOk: () => createFolder.mutate(folderName), confirmLoading: createFolder.isPending, children: _jsx(Input, { value: folderName, onChange: (event) => setFolderName(event.target.value), placeholder: "\u5206\u7C7B\u540D\u79F0", maxLength: 80 }) })] }));
}
