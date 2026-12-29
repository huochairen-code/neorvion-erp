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
import { downloadMaterialFile, fetchMaterialBlob, uploadMaterial } from '@/api/materials';
import { getCurrentIdentity } from '@/api/proposals';
import { CreativeHistoryDrawer } from '@/creative/CreativeHistoryDrawer';
import { CreativeResultViewer } from '@/creative/CreativeResultViewer';
import { CreativeTaskStatus } from '@/creative/CreativeTaskStatus';
import { CreativeWorkbench } from '@/creative/CreativeWorkbench';
import { MaterialPicker } from '@/creative/MaterialPicker';
import { MaterialThumbnail } from '@/creative/MaterialThumbnail';
import { useCopilotStore } from '@/store';

const TEMPLATES = [
  {
    key: 'background',
    label: '更换背景',
    prompt: '保留第一张图中的商品主体，将背景替换为干净的工作室场景',
  },
  { key: 'style', label: '风格转换', prompt: '保持商品结构不变，转换为高级感商业摄影风格' },
  { key: 'scene', label: '商品场景化', prompt: '把第一张图中的商品放入真实生活使用场景，光线自然' },
  { key: 'light', label: '光影调整', prompt: '保持构图，增强暖色柔和光影，突出商品质感' },
  {
    key: 'merge',
    label: '多图融合',
    prompt: '保留第一张图中的商品，参考第二张图的场景和氛围生成营销图',
  },
  { key: 'custom', label: '自定义编辑', prompt: '' },
];

function newClientId() {
  return `ui-${crypto.randomUUID()}`;
}

async function openOriginal(id: number) {
  const blob = await fetchMaterialBlob(id, 'original');
  const url = URL.createObjectURL(blob);
  window.open(url, '_blank', 'noopener');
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
  const [historyOpen, setHistoryOpen] = useState(false);
  const fileRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    if (initialIds.length) setSourceIds(initialIds);
  }, [initialIds]);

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
    setHistoryOpen(false);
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

  if (!canRead) {
    return (
      <div className="nv-page-body grid place-items-center">
        <Empty description="没有查看创作任务的权限" />
      </div>
    );
  }

  return (
    <>
      <CreativeWorkbench
        title="图片编辑"
        icon={PencilRuler}
        hint="快捷指令只是 Prompt 模板，不保证精确局部修改。"
        historyLabel="任务与版本"
        onOpenHistory={() => setHistoryOpen(true)}
        params={
          <>
            <div className="cw-templates">
              {TEMPLATES.map((item) => (
                <Button
                  key={item.key}
                  size="small"
                  onClick={() => item.prompt && setPrompt(item.prompt)}
                >
                  {item.label}
                </Button>
              ))}
            </div>
            <label className="cw-label">参考图（1～4）</label>
            <div className="cw-refs">
              {sourceIds.map((id, index) => (
                <div key={id} className="cw-ref">
                  <MaterialThumbnail id={id} alt={`参考图 ${index + 1}`} fit="cover" />
                  <div>
                    <div className="cw-hint" style={{ margin: 0 }}>
                      {index === 0 ? '主图' : `参考 ${index + 1}`}
                    </div>
                    <div className="cw-actions">
                      <Button size="small" onClick={() => move(index, -1)} disabled={index === 0}>
                        上移
                      </Button>
                      <Button
                        size="small"
                        onClick={() => move(index, 1)}
                        disabled={index === sourceIds.length - 1}
                      >
                        下移
                      </Button>
                      <Button
                        size="small"
                        onClick={() =>
                          setSourceIds((current) => current.filter((item) => item !== id))
                        }
                      >
                        移除
                      </Button>
                    </div>
                  </div>
                </div>
              ))}
            </div>
            <div className="cw-actions">
              <Button
                icon={<Plus size={14} />}
                onClick={() => setPickerOpen(true)}
                disabled={sourceIds.length >= 4}
              >
                素材库
              </Button>
              <Button
                icon={<Upload size={14} />}
                onClick={() => fileRef.current?.click()}
                disabled={sourceIds.length >= 4}
              >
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
            <label className="cw-label">编辑指令</label>
            <Input.TextArea
              value={prompt}
              onChange={(event) => setPrompt(event.target.value)}
              rows={5}
              maxLength={models.data?.edit_prompt_max ?? 2000}
            />
            <label className="cw-label">输出档位 / 数量</label>
            <Select
              value={size}
              onChange={setSize}
              options={editSizes.map((item) => ({ value: item.size, label: item.ratio }))}
            />
            <Select
              className="mt-2"
              value={count}
              onChange={setCount}
              options={[1, 2, 3, 4].map((item) => ({ value: item, label: `${item} 张` }))}
            />
            <details className="cw-advanced">
              <summary>高级设置</summary>
              <label className="cw-label">反向提示词</label>
              <Input.TextArea
                value={negative}
                onChange={(event) => setNegative(event.target.value)}
                rows={2}
              />
              <div className="cw-switch">
                <span>Prompt 自动扩展</span>
                <Switch size="small" checked={extend} onChange={setExtend} />
              </div>
              <div className="cw-switch">
                <span>右下角水印</span>
                <Switch size="small" checked={watermark} onChange={setWatermark} />
              </div>
              <div className="cw-switch">
                <span>原图与结果对比</span>
                <Switch size="small" checked={compare} onChange={setCompare} />
              </div>
            </details>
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
              <p className="cw-hint">没有图片编辑权限</p>
            )}
            {!models.data?.api_key_configured ? (
              <p className="cw-hint">未配置图像密钥，无法发起真实编辑。</p>
            ) : (
              <p className="cw-hint">结果保存为新素材，不覆盖原图。</p>
            )}
          </>
        }
        stage={
          !task ? (
            <div className="grid h-full place-items-center">
              <Empty description="选择参考图并填写指令后开始编辑。" />
            </div>
          ) : (
            <>
              <CreativeTaskStatus
                status={task.status}
                extra={[
                  task.model,
                  task.duration_ms != null ? `${Math.round(task.duration_ms / 1000)}s` : '',
                ]
                  .filter(Boolean)
                  .join(' · ')}
              />
              {busy ? <div className="cw-bar" aria-hidden="true" /> : null}
              {task.error_message ? <p className="cw-error">{task.error_message}</p> : null}
              <div className={compare ? 'cw-results' : 'cw-preview'}>
                {compare && (task.inputs ?? [])[0] ? (
                  <CreativeResultViewer
                    materialId={task.inputs![0].material_id}
                    alt="原图"
                    caption="原图"
                    onOpen={setZoomId}
                    actions={
                      <Button
                        size="small"
                        onClick={() => void openOriginal(task.inputs![0].material_id)}
                      >
                        放大
                      </Button>
                    }
                  />
                ) : null}
                {task.results.map((item) => (
                  <CreativeResultViewer
                    key={item.material_id}
                    materialId={item.material_id}
                    alt={item.name || task.prompt}
                    onOpen={setZoomId}
                    actions={
                      <>
                        <Button size="small" onClick={() => void openOriginal(item.material_id)}>
                          放大
                        </Button>
                        <Button
                          size="small"
                          icon={<Download size={12} />}
                          onClick={() =>
                            void downloadMaterialFile(
                              item.material_id,
                              `${item.name || 'edit'}.png`,
                            )
                          }
                        >
                          下载
                        </Button>
                        <Link to="/materials">素材库</Link>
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
                      </>
                    }
                  />
                ))}
              </div>
              {canEdit ? (
                <div className="cw-actions">
                  <Button icon={<RotateCcw size={14} />} onClick={() => retry.mutate(task.id)}>
                    使用相同参数重新编辑
                  </Button>
                </div>
              ) : null}
            </>
          )
        }
      />
      <CreativeHistoryDrawer
        open={historyOpen}
        title="任务与版本"
        items={(recent.data?.items ?? []).map((item) => ({
          id: item.id,
          prompt: item.prompt,
          status: item.status,
          created_at: item.created_at,
          thumbId: item.results[0]?.material_id,
        }))}
        activeId={activeId}
        extra={
          (lineage.data?.derivatives ?? []).length ? (
            <div className="mb-4">
              <div className="cw-title">派生版本</div>
              {(lineage.data?.derivatives ?? []).map((item) => (
                <button
                  key={`${item.task_id}-${item.material_id}`}
                  type="button"
                  className="cw-history-item"
                  onClick={() => {
                    setSourceIds([item.material_id]);
                    setHistoryOpen(false);
                  }}
                >
                  <div className="cw-history-thumb">
                    <MaterialThumbnail id={item.material_id} alt={item.prompt || ''} fit="cover" />
                  </div>
                  <div>
                    <div className="cw-history-prompt">{item.prompt}</div>
                    <div className="cw-history-meta">{item.status}</div>
                  </div>
                </button>
              ))}
            </div>
          ) : null
        }
        onClose={() => setHistoryOpen(false)}
        onSelect={(id) => {
          const item = recent.data?.items.find((row) => row.id === id);
          if (item) applyTask(item);
        }}
      />
      <Modal
        title="图片预览"
        open={zoomId != null}
        onCancel={() => setZoomId(null)}
        footer={null}
        width={720}
      >
        {zoomId != null ? <MaterialThumbnail id={zoomId} alt="放大预览" /> : null}
      </Modal>
      <MaterialPicker
        open={pickerOpen}
        onClose={() => setPickerOpen(false)}
        disabledIds={sourceIds}
        onPick={(id) =>
          setSourceIds((current) => (current.length >= 4 ? current : [...current, id]))
        }
      />
    </>
  );
}
