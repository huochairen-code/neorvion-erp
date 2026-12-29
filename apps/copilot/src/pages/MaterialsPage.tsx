import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  Button,
  Dropdown,
  Empty,
  Input,
  Modal,
  Pagination,
  Result,
  Select,
  Spin,
  Tag,
  Tooltip,
  message,
} from 'antd';
import {
  Download,
  FolderPlus,
  Grid2x2,
  List,
  MoreHorizontal,
  Search,
  Star,
  Trash2,
  Upload,
} from 'lucide-react';
import { useEffect, useMemo, useRef, useState, type ChangeEvent } from 'react';
import { useNavigate } from 'react-router-dom';
import {
  batchDownloadMaterials,
  batchMaterials,
  createMaterialFolder,
  deleteMaterial,
  deleteMaterialFolder,
  downloadMaterialFile,
  favoriteMaterial,
  fetchMaterialBlob,
  getMaterial,
  listMaterialNav,
  listMaterials,
  patchMaterial,
  purgeMaterial,
  restoreMaterial,
  uploadMaterial,
  type Material,
  type MaterialListParams,
} from '@/api/materials';
import { getCurrentIdentity } from '@/api/proposals';
import { useCopilotStore } from '@/store';

const SOURCE_LABEL: Record<string, string> = {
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

type Scope = { kind: 'all' | 'uncategorized' | 'favorites' | 'trash' } | { kind: 'folder'; id: number };

function formatSize(bytes: number) {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

function fileTypeLabel(mime: string) {
  if (mime === 'image/jpeg') return 'JPEG';
  if (mime === 'image/webp') return 'WebP';
  return 'PNG';
}

function useObjectUrl(blob?: Blob) {
  const [url, setUrl] = useState<string>();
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

function MaterialImage({
  id,
  alt,
  kind,
  className,
}: {
  id: number;
  alt: string;
  kind: 'preview' | 'original';
  className?: string;
}) {
  const tenantId = useCopilotStore((s) => s.tenantId);
  const query = useQuery({
    queryKey: ['tenant', tenantId, 'material-blob', id, kind],
    queryFn: ({ signal }) => fetchMaterialBlob(id, kind, signal),
    staleTime: 5 * 60_000,
  });
  const url = useObjectUrl(query.data);
  if (query.isError) return <div className="dam-thumb-missing">文件缺失</div>;
  if (!url) return <div className="dam-thumb-skeleton">加载中</div>;
  return <img src={url} alt={alt} className={className} />;
}

export default function MaterialsPage() {
  const tenantId = useCopilotStore((s) => s.tenantId);
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const fileRef = useRef<HTMLInputElement>(null);
  const [scope, setScope] = useState<Scope>({ kind: 'all' });
  const [keyword, setKeyword] = useState('');
  const [mimeType, setMimeType] = useState<string>();
  const [sourceType, setSourceType] = useState<string>();
  const [tagId, setTagId] = useState<number>();
  const [sort, setSort] = useState('created_at_desc');
  const [view, setView] = useState<'grid' | 'list'>('grid');
  const [page, setPage] = useState(1);
  const [selectedId, setSelectedId] = useState<number | null>(null);
  const [checked, setChecked] = useState<number[]>([]);
  const [folderName, setFolderName] = useState('');
  const [folderOpen, setFolderOpen] = useState(false);
  const key = ['tenant', tenantId, 'materials'] as const;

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

  const listParams = useMemo<MaterialListParams>(() => {
    const params: MaterialListParams = {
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
    queryFn: ({ signal }) => getMaterial(selectedId!, signal),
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
    onError: (error: Error) => message.error(error.message),
  });
  const favorite = useMutation({
    mutationFn: ({ id, enabled }: { id: number; enabled: boolean }) => favoriteMaterial(id, enabled),
    onSuccess: refresh,
  });
  const remove = useMutation({
    mutationFn: deleteMaterial,
    onSuccess: () => {
      message.success('已移入回收站');
      setSelectedId(null);
      refresh();
    },
    onError: (error: Error) => message.error(error.message),
  });
  const restore = useMutation({
    mutationFn: restoreMaterial,
    onSuccess: () => {
      message.success('已恢复');
      refresh();
    },
    onError: (error: Error) => message.error(error.message),
  });
  const purge = useMutation({
    mutationFn: purgeMaterial,
    onSuccess: () => {
      message.success('已永久删除');
      setSelectedId(null);
      refresh();
    },
    onError: (error: Error) => message.error(error.message),
  });
  const rename = useMutation({
    mutationFn: ({ id, name }: { id: number; name: string }) => patchMaterial(id, { name }),
    onSuccess: refresh,
  });
  const move = useMutation({
    mutationFn: ({ id, folder_id }: { id: number; folder_id: number | null }) =>
      patchMaterial(id, folder_id == null ? { clear_folder: true } : { folder_id }),
    onSuccess: refresh,
  });
  const saveTags = useMutation({
    mutationFn: ({ id, tags }: { id: number; tags: string[] }) => patchMaterial(id, { tags }),
    onSuccess: refresh,
  });
  const createFolder = useMutation({
    mutationFn: createMaterialFolder,
    onSuccess: () => {
      setFolderOpen(false);
      setFolderName('');
      refresh();
    },
    onError: (error: Error) => message.error(error.message),
  });
  const dropFolder = useMutation({
    mutationFn: deleteMaterialFolder,
    onSuccess: () => {
      setScope({ kind: 'all' });
      refresh();
    },
    onError: (error: Error) => message.error(error.message),
  });

  const onFiles = (event: ChangeEvent<HTMLInputElement>) => {
    const files = Array.from(event.target.files ?? []);
    event.target.value = '';
    files.forEach((file) => {
      const form = new FormData();
      form.append('file', file);
      form.append('name', file.name.replace(/\.[^.]+$/, ''));
      if (scope.kind === 'folder') form.append('folder_id', String(scope.id));
      upload.mutate(form);
    });
  };

  const toggleChecked = (id: number, on: boolean) => {
    setChecked((current) => (on ? [...current, id] : current.filter((item) => item !== id)));
  };

  const runBatch = async (action: 'delete' | 'restore' | 'purge' | 'move', folderId?: number | null) => {
    if (!checked.length) return;
    const result = await batchMaterials(action, checked, folderId);
    message.success(`已处理 ${result.affected} 项`);
    setChecked([]);
    refresh();
  };

  if (identity.isPending) {
    return (
      <div className="flex h-full items-center justify-center">
        <Spin />
      </div>
    );
  }
  if (!canRead) {
    return <Result status="403" title="无权限" subTitle="当前身份缺少 copilot:material:read" />;
  }

  const folders = nav.data?.folders ?? [];
  const tags = nav.data?.tags ?? [];
  const inTrash = scope.kind === 'trash';

  return (
    <div className="dam-workbench">
      <div className="dam-toolbar">
        <Input
          allowClear
          prefix={<Search size={14} />}
          placeholder="搜索素材"
          value={keyword}
          onChange={(event) => {
            setKeyword(event.target.value);
            setPage(1);
          }}
          style={{ width: 220 }}
        />
        <Select
          allowClear
          placeholder="类型"
          options={TYPE_OPTIONS}
          value={mimeType}
          onChange={(value) => {
            setMimeType(value);
            setPage(1);
          }}
          style={{ width: 110 }}
        />
        <Select
          allowClear
          placeholder="来源"
          options={Object.entries(SOURCE_LABEL).map(([value, label]) => ({ value, label }))}
          value={sourceType}
          onChange={(value) => {
            setSourceType(value);
            setPage(1);
          }}
          style={{ width: 120 }}
        />
        <Select
          allowClear
          placeholder="标签"
          options={tags.map((item) => ({ value: item.id, label: item.name }))}
          value={tagId}
          onChange={(value) => {
            setTagId(value);
            setPage(1);
          }}
          style={{ width: 120 }}
        />
        <Select
          value={sort}
          onChange={setSort}
          style={{ width: 140 }}
          options={[
            { value: 'created_at_desc', label: '最新上传' },
            { value: 'created_at_asc', label: '最早上传' },
            { value: 'name_asc', label: '名称 A-Z' },
            { value: 'name_desc', label: '名称 Z-A' },
            { value: 'size_desc', label: '文件从大到小' },
          ]}
        />
        <Button
          icon={view === 'grid' ? <Grid2x2 size={14} /> : <List size={14} />}
          onClick={() => setView((current) => (current === 'grid' ? 'list' : 'grid'))}
        >
          {view === 'grid' ? '网格' : '列表'}
        </Button>
        <div className="ml-auto flex gap-2">
          {canUpdate ? (
            <Button icon={<FolderPlus size={14} />} onClick={() => setFolderOpen(true)}>
              新建分类
            </Button>
          ) : null}
          {canUpload ? (
            <Button type="primary" icon={<Upload size={14} />} loading={upload.isPending} onClick={() => fileRef.current?.click()}>
              上传素材
            </Button>
          ) : null}
        </div>
        <input ref={fileRef} type="file" accept="image/png,image/jpeg,image/webp" multiple hidden onChange={onFiles} />
      </div>
      <div className={`dam-body ${selected ? 'has-detail' : ''}`}>
        <aside className="dam-rail copilot-scroll">
          <button type="button" className={`dam-rail-item ${scope.kind === 'all' ? 'active' : ''}`} onClick={() => { setScope({ kind: 'all' }); setPage(1); }}>
            <span>全部素材</span>
            <span>{nav.data?.total_active ?? 0}</span>
          </button>
          <button type="button" className={`dam-rail-item ${scope.kind === 'favorites' ? 'active' : ''}`} onClick={() => { setScope({ kind: 'favorites' }); setPage(1); }}>
            <span>我的收藏</span>
            <span>{nav.data?.favorite_count ?? 0}</span>
          </button>
          <button type="button" className={`dam-rail-item ${scope.kind === 'trash' ? 'active' : ''}`} onClick={() => { setScope({ kind: 'trash' }); setPage(1); }}>
            <span>回收站</span>
            <span>{nav.data?.total_deleted ?? 0}</span>
          </button>
          <div className="dam-rail-label">素材分类</div>
          <button type="button" className={`dam-folder-item ${scope.kind === 'uncategorized' ? 'active' : ''}`} onClick={() => { setScope({ kind: 'uncategorized' }); setPage(1); }}>
            未分类
          </button>
          {folders.map((folder) => (
            <div key={folder.id} className="flex items-center">
              <button
                type="button"
                className={`dam-folder-item ${scope.kind === 'folder' && scope.id === folder.id ? 'active' : ''}`}
                onClick={() => { setScope({ kind: 'folder', id: folder.id }); setPage(1); }}
              >
                <span className="truncate">{folder.name}</span>
                <span>{folder.material_count}</span>
              </button>
              {canDelete ? (
                <button
                  type="button"
                  className="dam-icon-btn"
                  title="删除分类"
                  onClick={() =>
                    Modal.confirm({
                      title: '删除分类？',
                      content: '素材会回到未分类，不会删除文件。',
                      onOk: () => dropFolder.mutateAsync(folder.id),
                    })
                  }
                >
                  <Trash2 size={12} />
                </button>
              ) : null}
            </div>
          ))}
        </aside>
        <section className="dam-main">
          {list.isPending ? (
            <div className="grid place-items-center h-full">
              <Spin />
            </div>
          ) : list.isError ? (
            <div className="grid place-items-center h-full">
              <Empty description={list.error instanceof Error ? list.error.message : '加载失败'} />
            </div>
          ) : items.length === 0 ? (
            <div className="grid place-items-center h-full">
              <Empty description={inTrash ? '回收站为空' : '还没有素材，上传一张 PNG / JPEG / WebP'} />
            </div>
          ) : view === 'grid' ? (
            <div className="dam-grid copilot-scroll min-h-0 flex-1 overflow-auto">
              {items.map((item) => (
                <article
                  key={item.id}
                  className={`dam-card ${selectedId === item.id || checked.includes(item.id) ? 'selected' : ''}`}
                  onClick={() => setSelectedId(item.id)}
                >
                  <div className="dam-card-thumb">
                    <label className="dam-check" onClick={(event) => event.stopPropagation()}>
                      <input
                        type="checkbox"
                        checked={checked.includes(item.id)}
                        onChange={(event) => toggleChecked(item.id, event.target.checked)}
                      />
                    </label>
                    <MaterialImage id={item.id} alt={item.name} kind="preview" />
                    <div className="dam-card-actions" onClick={(event) => event.stopPropagation()}>
                      <Tooltip title={item.is_favorite ? '取消收藏' : '收藏'}>
                        <button type="button" className="dam-icon-btn" onClick={() => favorite.mutate({ id: item.id, enabled: !item.is_favorite })}>
                          <Star size={14} fill={item.is_favorite ? 'currentColor' : 'none'} />
                        </button>
                      </Tooltip>
                      <Tooltip title="下载">
                        <button type="button" className="dam-icon-btn" onClick={() => void downloadMaterialFile(item.id, item.original_filename)}>
                          <Download size={14} />
                        </button>
                      </Tooltip>
                    </div>
                  </div>
                  <div className="dam-card-meta">
                    <div className="dam-card-name">{item.name}</div>
                    <div className="dam-card-sub">
                      {fileTypeLabel(item.mime_type)} · {formatSize(item.file_size)} · {SOURCE_LABEL[item.source_type] ?? item.source_type}
                    </div>
                  </div>
                </article>
              ))}
            </div>
          ) : (
            <div className="dam-list copilot-scroll min-h-0 flex-1">
              {items.map((item) => (
                <div
                  key={item.id}
                  className={`dam-list-row ${selectedId === item.id ? 'selected' : ''}`}
                  onClick={() => setSelectedId(item.id)}
                >
                  <input
                    type="checkbox"
                    checked={checked.includes(item.id)}
                    onChange={(event) => toggleChecked(item.id, event.target.checked)}
                    onClick={(event) => event.stopPropagation()}
                  />
                  <div className="dam-list-thumb">
                    <MaterialImage id={item.id} alt={item.name} kind="preview" />
                  </div>
                  <div className="min-w-0">
                    <div className="dam-card-name">{item.name}</div>
                    <div className="dam-card-sub">{item.original_filename}</div>
                  </div>
                  <span>{fileTypeLabel(item.mime_type)}</span>
                  <span>{formatSize(item.file_size)}</span>
                  <span className="dam-source">{SOURCE_LABEL[item.source_type] ?? item.source_type}</span>
                  <span className="text-xs text-[color:var(--nv-text-secondary)]">{new Date(item.created_at).toLocaleString()}</span>
                </div>
              ))}
            </div>
          )}
          <div className="flex items-center justify-between px-4 py-2">
            <Pagination
              size="small"
              current={page}
              pageSize={listParams.page_size}
              total={list.data?.total ?? 0}
              onChange={setPage}
              showSizeChanger={false}
            />
            {checked.length ? (
              <div className="dam-bulk">
                <span>已选 {checked.length} 项</span>
                <Button size="small" onClick={() => void batchDownloadMaterials(checked)}>
                  批量下载
                </Button>
                {canUpdate && !inTrash ? (
                  <Select
                    size="small"
                    placeholder="移动到分类"
                    style={{ width: 140 }}
                    options={[{ value: 0, label: '未分类' }, ...folders.map((item) => ({ value: item.id, label: item.name }))]}
                    onChange={(value) => void runBatch('move', value === 0 ? null : Number(value))}
                  />
                ) : null}
                {canDelete && !inTrash ? (
                  <Button size="small" danger onClick={() => void runBatch('delete')}>
                    批量删除
                  </Button>
                ) : null}
                {canUpdate && inTrash ? (
                  <Button size="small" onClick={() => void runBatch('restore')}>
                    批量恢复
                  </Button>
                ) : null}
                {canDelete && inTrash ? (
                  <Button size="small" danger onClick={() => void runBatch('purge')}>
                    批量永久删除
                  </Button>
                ) : null}
                <Button size="small" onClick={() => setChecked([])}>
                  取消选择
                </Button>
              </div>
            ) : null}
          </div>
        </section>
        {selected ? (
          <aside className="dam-detail copilot-scroll">
            <div className="dam-detail-preview">
              <MaterialImage id={selected.id} alt={selected.name} kind="original" />
            </div>
            <Input
              className="mt-3"
              defaultValue={selected.name}
              disabled={!canUpdate || inTrash}
              key={selected.id}
              onBlur={(event) => {
                const name = event.target.value.trim();
                if (name && name !== selected.name) rename.mutate({ id: selected.id, name });
              }}
            />
            <dl className="mt-3 grid grid-cols-[84px_1fr] gap-y-2 text-xs text-[color:var(--nv-text-secondary)]">
              <dt>尺寸</dt>
              <dd className="m-0 text-[color:var(--nv-text-primary)]">
                {selected.width} × {selected.height}
              </dd>
              <dt>大小</dt>
              <dd className="m-0 text-[color:var(--nv-text-primary)]">{formatSize(selected.file_size)}</dd>
              <dt>类型</dt>
              <dd className="m-0 text-[color:var(--nv-text-primary)]">{selected.mime_type}</dd>
              <dt>来源</dt>
              <dd className="m-0">
                <span className="dam-source">{SOURCE_LABEL[selected.source_type] ?? selected.source_type}</span>
              </dd>
              <dt>创建者</dt>
              <dd className="m-0 text-[color:var(--nv-text-primary)]">用户 #{selected.created_by}</dd>
              <dt>创建时间</dt>
              <dd className="m-0 text-[color:var(--nv-text-primary)]">{new Date(selected.created_at).toLocaleString()}</dd>
              <dt>摘要</dt>
              <dd className="m-0 break-all text-[color:var(--nv-text-primary)]">{selected.checksum}</dd>
              <dt>文件</dt>
              <dd className="m-0">{selected.file_available === false ? '底层文件缺失' : '可访问'}</dd>
            </dl>
            {canUpdate && !inTrash ? (
              <Select
                className="mt-3 w-full"
                value={selected.folder_id ?? 0}
                options={[{ value: 0, label: '未分类' }, ...folders.map((item) => ({ value: item.id, label: item.name }))]}
                onChange={(value) => move.mutate({ id: selected.id, folder_id: value === 0 ? null : Number(value) })}
              />
            ) : (
              <div className="mt-3 text-xs text-[color:var(--nv-text-secondary)]">分类：{selected.folder_name ?? '未分类'}</div>
            )}
            <div className="mt-3">
              {selected.tags.map((tag) => (
                <Tag key={tag.id}>{tag.name}</Tag>
              ))}
            </div>
            {canUpdate && !inTrash ? (
              <Input
                className="mt-2"
                placeholder="回车添加标签，逗号分隔"
                onPressEnter={(event) => {
                  const value = (event.target as HTMLInputElement).value;
                  const next = [...selected.tags.map((item) => item.name), ...value.split(',').map((item) => item.trim())].filter(Boolean);
                  saveTags.mutate({ id: selected.id, tags: next });
                  (event.target as HTMLInputElement).value = '';
                }}
              />
            ) : null}
            <div className="mt-4 flex flex-wrap gap-2">
              <Button icon={<Star size={14} />} onClick={() => favorite.mutate({ id: selected.id, enabled: !selected.is_favorite })}>
                {selected.is_favorite ? '取消收藏' : '收藏'}
              </Button>
              <Button icon={<Download size={14} />} onClick={() => void downloadMaterialFile(selected.id, selected.original_filename)}>
                下载
              </Button>
              {canEdit && !inTrash ? (
                <Button onClick={() => navigate(`/image-editing?materialIds=${selected.id}&from=materials`)}>
                  AI 编辑
                </Button>
              ) : null}
              {canCreative ? (
                <Button onClick={() => navigate(`/image-editing?materialIds=${selected.id}`)}>查看派生版本</Button>
              ) : null}
              {canDelete && !inTrash ? (
                <Button danger icon={<Trash2 size={14} />} onClick={() => remove.mutate(selected.id)}>
                  删除
                </Button>
              ) : null}
              {canUpdate && inTrash ? <Button onClick={() => restore.mutate(selected.id)}>恢复</Button> : null}
              {canDelete && inTrash ? (
                <Button danger onClick={() => purge.mutate(selected.id)}>
                  永久删除
                </Button>
              ) : null}
              <Dropdown
                menu={{
                  items: [
                    { key: 'close', label: '关闭详情', onClick: () => setSelectedId(null) },
                  ],
                }}
              >
                <Button icon={<MoreHorizontal size={14} />} />
              </Dropdown>
            </div>
          </aside>
        ) : null}
      </div>
      <Modal
        title="新建分类"
        open={folderOpen}
        onCancel={() => setFolderOpen(false)}
        onOk={() => createFolder.mutate(folderName)}
        confirmLoading={createFolder.isPending}
      >
        <Input value={folderName} onChange={(event) => setFolderName(event.target.value)} placeholder="分类名称" maxLength={80} />
      </Modal>
    </div>
  );
}
