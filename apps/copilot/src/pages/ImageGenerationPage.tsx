import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Button, Empty, Input, Select, Switch, message } from 'antd';
import { Download, RotateCcw, Sparkles } from 'lucide-react';
import { useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import {
  TERMINAL_CREATIVE,
  cancelGeneration,
  createGeneration,
  fetchCreativeModels,
  getGeneration,
  listGenerations,
  retryGeneration,
  type CreativeTask,
} from '@/api/creative';
import { downloadMaterialFile, fetchMaterialBlob } from '@/api/materials';
import { getCurrentIdentity } from '@/api/proposals';
import { CreativeHistoryDrawer } from '@/creative/CreativeHistoryDrawer';
import { CreativeResultViewer } from '@/creative/CreativeResultViewer';
import { CreativeTaskStatus } from '@/creative/CreativeTaskStatus';
import { CreativeWorkbench } from '@/creative/CreativeWorkbench';
import { useCopilotStore } from '@/store';

function newClientId() {
  return `ui-${crypto.randomUUID()}`;
}

async function openOriginal(id: number) {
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
  const key = ['tenant', tenantId, 'creative'] as const;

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
  const [activeId, setActiveId] = useState<number | null>(null);
  const [historyOpen, setHistoryOpen] = useState(false);
  const [activeResult, setActiveResult] = useState(0);

  const recent = useQuery({
    queryKey: [...key, 'recent'],
    queryFn: ({ signal }) => listGenerations({ recent: true, page_size: 12 }, signal),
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

  const sizes = models.data?.sizes ?? [{ ratio: '1:1', size: '1280*1280' }];
  const ratio = useMemo(
    () => sizes.find((item) => item.size === size)?.ratio ?? '自定义',
    [size, sizes],
  );

  const applyTask = (task: CreativeTask) => {
    setActiveId(task.id);
    setPrompt(task.prompt);
    setNegative(task.negative_prompt);
    setSize(task.parameters.size || '1280*1280');
    setCount(task.parameters.n || 1);
    setExtend(task.parameters.prompt_extend !== false);
    setWatermark(Boolean(task.parameters.watermark));
    setActiveResult(0);
    setHistoryOpen(false);
  };

  const create = useMutation({
    mutationFn: () =>
      createGeneration({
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
  const cancel = useMutation({
    mutationFn: cancelGeneration,
    onSuccess: () => void queryClient.invalidateQueries({ queryKey: key }),
    onError: (error: Error) => message.error(error.message),
  });

  const task = active.data;
  const busy = Boolean(task && !TERMINAL_CREATIVE.has(task.status));
  const current = task?.results[activeResult] ?? task?.results[0];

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
        title="图片生成"
        icon={Sparkles}
        hint={
          models.data?.api_key_configured
            ? '按张计费。关闭页面不会中断后台任务。'
            : '未配置图像密钥，无法发起真实生图。'
        }
        onOpenHistory={() => setHistoryOpen(true)}
        params={
          <>
            <label className="cw-label">正向提示词</label>
            <Input.TextArea
              value={prompt}
              onChange={(event) => setPrompt(event.target.value)}
              rows={7}
              maxLength={models.data?.prompt_max ?? 2100}
              placeholder="描述主体、场景、构图和风格"
            />
            <label className="cw-label">尺寸 / 数量</label>
            <Select
              value={size}
              onChange={setSize}
              options={sizes.map((item) => ({
                value: item.size,
                label: `${item.ratio} · ${item.size}`,
              }))}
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
                rows={3}
                maxLength={models.data?.negative_prompt_max ?? 500}
              />
              <div className="cw-switch">
                <span>Prompt 自动扩展</span>
                <Switch size="small" checked={extend} onChange={setExtend} />
              </div>
              <div className="cw-switch">
                <span>右下角水印</span>
                <Switch size="small" checked={watermark} onChange={setWatermark} />
              </div>
              <p className="cw-hint">模型 {models.data?.model ?? 'wan2.6-t2i'}</p>
            </details>
            {canGenerate ? (
              <Button
                type="primary"
                block
                loading={create.isPending}
                disabled={!models.data?.api_key_configured}
                onClick={() => create.mutate()}
              >
                开始生成
              </Button>
            ) : (
              <p className="cw-hint">没有生图权限</p>
            )}
          </>
        }
        stage={
          !task ? (
            <div className="grid h-full place-items-center">
              <Empty description="填写提示词后开始生成。" />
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
              {current ? (
                <div className="cw-preview">
                  <CreativeResultViewer
                    materialId={current.material_id}
                    alt={current.name || task.prompt}
                    actions={
                      <>
                        <Button size="small" onClick={() => void openOriginal(current.material_id)}>
                          原图
                        </Button>
                        <Button
                          size="small"
                          icon={<Download size={12} />}
                          onClick={() =>
                            void downloadMaterialFile(
                              current.material_id,
                              `${current.name || 'image'}.png`,
                            )
                          }
                        >
                          下载
                        </Button>
                        <Link to="/materials">素材库</Link>
                        <Link
                          to={`/image-editing?materialIds=${current.material_id}&from=generation`}
                        >
                          继续编辑
                        </Link>
                      </>
                    }
                  />
                </div>
              ) : !busy && task.status !== 'FAILED' ? (
                <Empty description="还没有入库的图片" />
              ) : null}
              {task.results.length > 1 ? (
                <div className="cw-actions">
                  {task.results.map((item, index) => (
                    <Button
                      key={item.material_id}
                      size="small"
                      type={index === activeResult ? 'primary' : 'default'}
                      onClick={() => setActiveResult(index)}
                    >
                      {index + 1}
                    </Button>
                  ))}
                </div>
              ) : null}
              <div className="cw-actions">
                {canGenerate ? (
                  <Button icon={<RotateCcw size={14} />} onClick={() => retry.mutate(task.id)}>
                    使用相同参数重新生成
                  </Button>
                ) : null}
                {canGenerate &&
                (task.status === 'PENDING' || task.status === 'SUBMISSION_UNKNOWN') ? (
                  <Button onClick={() => cancel.mutate(task.id)}>取消</Button>
                ) : null}
              </div>
            </>
          )
        }
      />
      <CreativeHistoryDrawer
        open={historyOpen}
        items={(recent.data?.items ?? []).map((item) => ({
          id: item.id,
          prompt: item.prompt,
          status: item.status,
          created_at: item.created_at,
          thumbId: item.results[0]?.material_id,
        }))}
        activeId={activeId}
        onClose={() => setHistoryOpen(false)}
        onSelect={(id) => {
          const item = recent.data?.items.find((row) => row.id === id);
          if (item) applyTask(item);
        }}
      />
    </>
  );
}
