import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Button, Empty, Input, Modal, Select, Switch, message } from 'antd';
import { Download, PencilRuler, Plus, RotateCcw, Upload } from 'lucide-react';
import { useEffect, useMemo, useRef, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import {
  TERMINAL_CREATIVE,
  createEdit,
  fetchCreativeModels,
  fetchMaterialLineage,
  getGeneration,
  listGenerations,
  retryGeneration,
  type CreativeTask,
} from '@/api/creative';
import {
  downloadMaterialFile,
  fetchMaterialBlob,
  listMaterials,
  uploadMaterial,
} from '@/api/materials';
import { getCurrentIdentity } from '@/api/proposals';
import { useCopilotStore } from '@/store';

const STATUS_LABEL: Record<string, string> = {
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

function ResultImage({
  id,
  alt,
  onOpen,
}: {
  id: number;
  alt: string;
  onOpen?: (id: number) => void;
}) {
  const tenantId = useCopilotStore((s) => s.tenantId);
  const query = useQuery({
    queryKey: ['tenant', tenantId, 'material-blob', id, 'preview'],
    queryFn: ({ signal }) => fetchMaterialBlob(id, 'preview', signal),
    staleTime: 5 * 60_000,
  });
  const url = useObjectUrl(query.data);
  if (query.isError) return <div className="studio-missing">文件缺失</div>;
  if (!url) return <div className="studio-missing">加载中</div>;
  if (onOpen) {
    return (
      <button type="button" className="studio-zoom" onClick={() => onOpen(id)} aria-label={`放大${alt}`}>
        <img src={url} alt={alt} />
      </button>
    );
  }
  return <img src={url} alt={alt} />;
}

async function openOriginal(id: number) {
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
  const key = ['tenant', tenantId, 'creative-edit'] as const;
  const models = useQuery({
    queryKey: [...key, 'models'],
    queryFn: ({ signal }) => fetchCreativeModels(signal),
    enabled: tenantId != null && canRead,
  });

  const initialIds = useMemo(
    () =>
      (params.get('materialIds') || params.get('materialId') || '')
        .split(',')
        .map((item) => Number(item.trim()))
        .filter((item) => Number.isInteger(item) && item > 0),
    [params],
  );
  const [sourceIds, setSourceIds] = useState<number[]>(initialIds);
  const [prompt, setPrompt] = useState(TEMPLATES[0].prompt);
  const [negative, setNegative] = useState('');
  const [size, setSize] = useState('1K');
  const [count, setCount] = useState(1);
  const [extend, setExtend] = useState(true);
  const [watermark, setWatermark] = useState(false);
  const [activeId, setActiveId] = useState<number | null>(null);
  const [pickerOpen, setPickerOpen] = useState(false);
  const [compare, setCompare] = useState(true);
  const [zoomId, setZoomId] = useState<number | null>(null);
  const fileRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    if (initialIds.length) setSourceIds(initialIds);
  }, [initialIds]);

  const picker = useQuery({
    queryKey: [...key, 'picker'],
    queryFn: ({ signal }) => listMaterials(signal, { page: 1, page_size: 24 }),
    enabled: pickerOpen && tenantId != null,
  });
  const recent = useQuery({
    queryKey: [...key, 'recent'],
    queryFn: ({ signal }) =>
      listGenerations({ recent: true, page_size: 12, task_type: 'IMAGE_EDIT' }, signal),
    enabled: tenantId != null && canRead,
    refetchInterval: (query) =>
      query.state.data?.items.some((item) => !TERMINAL_CREATIVE.has(item.status)) ? 3000 : false,
  });
  const active = useQuery({
    queryKey: [...key, 'task', activeId],
    queryFn: ({ signal }) => getGeneration(activeId!, signal),
    enabled: tenantId != null && canRead && activeId != null,
    refetchInterval: (query) => {
      const status = query.state.data?.status;
      if (!status || TERMINAL_CREATIVE.has(status)) return false;
      return 2000;
    },
  });
  const primaryId = sourceIds[0];
  const lineage = useQuery({
    queryKey: [...key, 'lineage', primaryId],
    queryFn: ({ signal }) => fetchMaterialLineage(primaryId, signal),
    enabled: tenantId != null && canRead && primaryId != null,
  });

  const applyTask = (task: CreativeTask) => {
    setActiveId(task.id);
    setPrompt(task.prompt);
    setNegative(task.negative_prompt);
    setSize(task.parameters.size || '1K');
    setCount(task.parameters.n || 1);
    setExtend(task.parameters.prompt_extend !== false);
    setWatermark(Boolean(task.parameters.watermark));
    const ids = (task.inputs ?? []).map((item) => item.material_id);
    if (ids.length) setSourceIds(ids);
  };

  const create = useMutation({
    mutationFn: () =>
      createEdit({
        prompt,
        source_material_ids: sourceIds,
        negative_prompt: negative,
        size,
        n: count,
        prompt_extend: extend,
        watermark,
        client_request_id: newClientId(),
        entry_point:
          params.get('from') === 'materials'
            ? 'MATERIAL_EDIT'
            : params.get('from') === 'generation'
              ? 'GENERATION_CONTINUE'
              : 'IMAGE_EDIT_PAGE',
      }),
    onSuccess: (task) => {
      applyTask(task);
      void queryClient.invalidateQueries({ queryKey: key });
    },
    onError: (error: Error) => message.error(error.message),
  });
  const retry = useMutation({
    mutationFn: retryGeneration,
    onSuccess: (task) => {
      applyTask(task);
      void queryClient.invalidateQueries({ queryKey: key });
    },
    onError: (error: Error) => message.error(error.message),
  });
  const upload = useMutation({
    mutationFn: (file: File) => {
      const form = new FormData();
      form.append('file', file);
      return uploadMaterial(form);
    },
    onSuccess: (material) => {
      setSourceIds((current) => (current.length >= 4 ? current : [...current, material.id]));
      message.success('已上传并加入参考图');
    },
    onError: (error: Error) => message.error(error.message),
  });

  const task = active.data;
  const busy = Boolean(task && !TERMINAL_CREATIVE.has(task.status));
  const editSizes = models.data?.edit_sizes ?? [
    { ratio: '1K', size: '1K' },
    { ratio: '2K', size: '2K' },
  ];

  if (!canRead) {
    return (
      <div className="nv-page-body grid place-items-center">
        <Empty description="没有查看创作任务的权限" />
      </div>
    );
  }

  const move = (index: number, delta: number) => {
    setSourceIds((current) => {
      const next = [...current];
      const target = index + delta;
      if (target < 0 || target >= next.length) return current;
      const [item] = next.splice(index, 1);
      next.splice(target, 0, item);
      return next;
    });
  };

  return (
    <div className="studio">
      <aside className="studio-pane studio-params copilot-scroll">
        <div className="studio-title">
          <PencilRuler size={16} />
          图片编辑
        </div>
        <p className="studio-hint">快捷指令只是 Prompt 模板，不保证精确局部修改。</p>
        <div className="studio-templates">
          {TEMPLATES.map((item) => (
            <Button key={item.key} size="small" onClick={() => item.prompt && setPrompt(item.prompt)}>
              {item.label}
            </Button>
          ))}
        </div>
        <label className="studio-label">参考图（1～4，顺序即模型输入顺序）</label>
        <div className="studio-refs">
          {sourceIds.map((id, index) => (
            <div key={id} className="studio-ref">
              <ResultImage id={id} alt={`参考图 ${index + 1}`} />
              <div className="studio-ref-meta">
                {index === 0 ? '主图' : `参考 ${index + 1}`}
                <div>
                  <Button size="small" onClick={() => move(index, -1)} disabled={index === 0}>
                    上移
                  </Button>
                  <Button size="small" onClick={() => move(index, 1)} disabled={index === sourceIds.length - 1}>
                    下移
                  </Button>
                  <Button size="small" onClick={() => setSourceIds((current) => current.filter((item) => item !== id))}>
                    移除
                  </Button>
                </div>
              </div>
            </div>
          ))}
        </div>
        <div className="studio-footer-actions">
          <Button icon={<Plus size={14} />} onClick={() => setPickerOpen(true)} disabled={sourceIds.length >= 4}>
            从素材库选择
          </Button>
          <Button icon={<Upload size={14} />} onClick={() => fileRef.current?.click()} disabled={sourceIds.length >= 4}>
            上传
          </Button>
          <input
            ref={fileRef}
            type="file"
            accept="image/png,image/jpeg,image/webp"
            hidden
            onChange={(event) => {
              const file = event.target.files?.[0];
              if (file) upload.mutate(file);
              event.target.value = '';
            }}
          />
        </div>
        <label className="studio-label">编辑指令</label>
        <Input.TextArea
          value={prompt}
          onChange={(event) => setPrompt(event.target.value)}
          rows={5}
          maxLength={models.data?.edit_prompt_max ?? 2000}
        />
        <label className="studio-label">反向提示词</label>
        <Input.TextArea value={negative} onChange={(event) => setNegative(event.target.value)} rows={2} />
        <label className="studio-label">输出档位</label>
        <Select
          value={size}
          onChange={setSize}
          options={editSizes.map((item) => ({ value: item.size, label: item.ratio }))}
        />
        <label className="studio-label">数量</label>
        <Select value={count} onChange={setCount} options={[1, 2, 3, 4].map((item) => ({ value: item, label: `${item} 张` }))} />
        <div className="studio-switch">
          <span>Prompt 自动扩展</span>
          <Switch size="small" checked={extend} onChange={setExtend} />
        </div>
        <div className="studio-switch">
          <span>右下角水印</span>
          <Switch size="small" checked={watermark} onChange={setWatermark} />
        </div>
        <div className="studio-switch">
          <span>原图与结果对比</span>
          <Switch size="small" checked={compare} onChange={setCompare} />
        </div>
        {!models.data?.api_key_configured ? (
          <p className="studio-hint">未配置图像密钥，无法发起真实编辑。</p>
        ) : (
          <p className="studio-hint">结果会保存为新素材，不覆盖原图。默认 1 张以控制费用。</p>
        )}
        {canEdit ? (
          <Button
            type="primary"
            block
            loading={create.isPending}
            disabled={!models.data?.api_key_configured || sourceIds.length === 0}
            onClick={() => create.mutate()}
          >
            开始编辑
          </Button>
        ) : (
          <p className="studio-hint">没有图片编辑权限</p>
        )}
      </aside>
      <section className="studio-stage">
        {!task ? (
          <Empty description="选择参考图并填写指令后开始编辑。" />
        ) : (
          <>
            <div className="studio-status">
              <strong>{STATUS_LABEL[task.status] ?? task.status}</strong>
              <span>{task.model}</span>
              {task.duration_ms != null ? <span>{Math.round(task.duration_ms / 1000)}s</span> : null}
            </div>
            {busy ? <div className="studio-bar" aria-hidden="true" /> : null}
            {task.error_message ? <p className="studio-error">{task.error_message}</p> : null}
            <div className={compare ? 'studio-compare' : 'studio-results'}>
              {compare && (task.inputs ?? [])[0] ? (
                <article className="studio-result">
                  <ResultImage id={task.inputs![0].material_id} alt="原图" onOpen={setZoomId} />
                  <div className="studio-result-actions">
                    原图
                    <Button size="small" onClick={() => void openOriginal(task.inputs![0].material_id)}>
                      放大
                    </Button>
                  </div>
                </article>
              ) : null}
              {task.results.map((item) => (
                <article key={item.material_id} className="studio-result">
                  <ResultImage id={item.material_id} alt={item.name || task.prompt} onOpen={setZoomId} />
                  <div className="studio-result-actions">
                    <Button size="small" onClick={() => void openOriginal(item.material_id)}>
                      放大
                    </Button>
                    <Button
                      size="small"
                      icon={<Download size={12} />}
                      onClick={() => void downloadMaterialFile(item.material_id, `${item.name || 'edit'}.png`)}
                    >
                      下载
                    </Button>
                    <Link to="/materials">查看素材</Link>
                    <Button
                      size="small"
                      onClick={() => {
                        setSourceIds([item.material_id]);
                        setParams({ materialIds: String(item.material_id) });
                        setActiveId(null);
                      }}
                    >
                      继续编辑
                    </Button>
                  </div>
                </article>
              ))}
            </div>
            {canEdit ? (
              <div className="studio-footer-actions">
                <Button icon={<RotateCcw size={14} />} onClick={() => retry.mutate(task.id)}>
                  使用相同参数重新编辑
                </Button>
              </div>
            ) : null}
          </>
        )}
      </section>
      <aside className="studio-pane studio-recent copilot-scroll">
        <div className="studio-title">最近编辑</div>
        {(recent.data?.items ?? []).length === 0 ? (
          <Empty description="暂无编辑任务" />
        ) : (
          recent.data?.items.map((item) => (
            <button
              key={item.id}
              type="button"
              className={`studio-recent-item ${activeId === item.id ? 'active' : ''}`}
              onClick={() => applyTask(item)}
            >
              <div className="studio-recent-thumb">
                {item.results[0] ? <ResultImage id={item.results[0].material_id} alt={item.prompt} /> : <span>{STATUS_LABEL[item.status]}</span>}
              </div>
              <div>
                <div className="studio-recent-prompt">{item.prompt}</div>
                <div className="studio-recent-meta">
                  {STATUS_LABEL[item.status]} · {new Date(item.created_at).toLocaleString()}
                </div>
              </div>
            </button>
          ))
        )}
        <div className="studio-title">派生版本</div>
        {(lineage.data?.derivatives ?? []).length === 0 ? (
          <Empty description="当前主图还没有派生版本" />
        ) : (
          lineage.data?.derivatives.map((item) => (
            <button
              key={`${item.task_id}-${item.material_id}`}
              type="button"
              className="studio-recent-item"
              onClick={() => setSourceIds([item.material_id])}
            >
              <div className="studio-recent-thumb">
                <ResultImage id={item.material_id} alt={item.prompt || ''} />
              </div>
              <div>
                <div className="studio-recent-prompt">{item.prompt}</div>
                <div className="studio-recent-meta">{item.status}</div>
              </div>
            </button>
          ))
        )}
      </aside>
      <Modal title="图片预览" open={zoomId != null} onCancel={() => setZoomId(null)} footer={null} width={720}>
        {zoomId != null ? <ResultImage id={zoomId} alt="放大预览" /> : null}
      </Modal>
      <Modal title="选择素材" open={pickerOpen} onCancel={() => setPickerOpen(false)} footer={null} width={640}>
        <div className="studio-results">
          {(picker.data?.items ?? []).map((item) => (
            <button
              key={item.id}
              type="button"
              className="studio-result"
              onClick={() => {
                setSourceIds((current) => (current.includes(item.id) || current.length >= 4 ? current : [...current, item.id]));
                setPickerOpen(false);
              }}
            >
              <ResultImage id={item.id} alt={item.name} />
              <div className="studio-result-actions">{item.name}</div>
            </button>
          ))}
        </div>
      </Modal>
    </div>
  );
}
