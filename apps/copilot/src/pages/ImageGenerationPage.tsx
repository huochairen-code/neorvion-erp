import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Button, Empty, Input, Select, Switch, message } from 'antd';
import { Download, RotateCcw, Sparkles } from 'lucide-react';
import { useEffect, useMemo, useState } from 'react';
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

function ResultImage({ id, alt }: { id: number; alt: string }) {
  const tenantId = useCopilotStore((s) => s.tenantId);
  const query = useQuery({
    queryKey: ['tenant', tenantId, 'material-blob', id, 'preview'],
    queryFn: ({ signal }) => fetchMaterialBlob(id, 'preview', signal),
    staleTime: 5 * 60_000,
  });
  const url = useObjectUrl(query.data);
  if (query.isError) return <div className="studio-missing">文件缺失</div>;
  if (!url) return <div className="studio-missing">加载中</div>;
  return <img src={url} alt={alt} />;
}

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

  if (!canRead) {
    return (
      <div className="nv-page-body grid place-items-center">
        <Empty description="没有查看创作任务的权限" />
      </div>
    );
  }

  return (
    <div className="studio">
      <aside className="studio-pane studio-params copilot-scroll">
        <div className="studio-title">
          <Sparkles size={16} />
          图片生成
        </div>
        <label className="studio-label">模型</label>
        <Input value={models.data?.model ?? 'wan2.6-t2i'} disabled />
        <label className="studio-label">正向提示词</label>
        <Input.TextArea
          value={prompt}
          onChange={(event) => setPrompt(event.target.value)}
          rows={6}
          maxLength={models.data?.prompt_max ?? 2100}
          placeholder="描述主体、场景、构图和风格"
        />
        <label className="studio-label">反向提示词</label>
        <Input.TextArea
          value={negative}
          onChange={(event) => setNegative(event.target.value)}
          rows={3}
          maxLength={models.data?.negative_prompt_max ?? 500}
          placeholder="不希望出现的内容"
        />
        <label className="studio-label">尺寸</label>
        <Select
          value={size}
          onChange={setSize}
          options={sizes.map((item) => ({
            value: item.size,
            label: `${item.ratio} · ${item.size}`,
          }))}
        />
        <label className="studio-label">数量</label>
        <Select
          value={count}
          onChange={setCount}
          options={[1, 2, 3, 4].map((item) => ({ value: item, label: `${item} 张` }))}
        />
        <div className="studio-switch">
          <span>Prompt 自动扩展</span>
          <Switch size="small" checked={extend} onChange={setExtend} />
        </div>
        <div className="studio-switch">
          <span>右下角水印</span>
          <Switch size="small" checked={watermark} onChange={setWatermark} />
        </div>
        {!models.data?.api_key_configured ? (
          <p className="studio-hint">未配置图像密钥，无法发起真实生图。</p>
        ) : (
          <p className="studio-hint">按张计费。关闭页面不会中断后台任务。</p>
        )}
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
          <p className="studio-hint">没有生图权限</p>
        )}
      </aside>
      <section className="studio-stage">
        {!task ? (
          <Empty description="填写提示词后开始生成。没有虚假进度条。" />
        ) : (
          <>
            <div className="studio-status">
              <strong>{STATUS_LABEL[task.status] ?? task.status}</strong>
              <span>{task.model}</span>
              {task.duration_ms != null ? <span>{Math.round(task.duration_ms / 1000)}s</span> : null}
            </div>
            {busy ? <div className="studio-bar" aria-hidden="true" /> : null}
            {task.error_message ? <p className="studio-error">{task.error_message}</p> : null}
            {task.results.length ? (
              <div className="studio-results">
                {task.results.map((item) => (
                  <article key={item.material_id} className="studio-result">
                    <ResultImage id={item.material_id} alt={item.name || task.prompt} />
                    <div className="studio-result-actions">
                      <Button
                        size="small"
                        onClick={() => void openOriginal(item.material_id)}
                      >
                        原图预览
                      </Button>
                      <Button
                        size="small"
                        icon={<Download size={12} />}
                        onClick={() => void downloadMaterialFile(item.material_id, `${item.name || 'image'}.png`)}
                      >
                        下载
                      </Button>
                      <Link to="/materials">查看素材</Link>
                      <Link to={`/image-editing?materialIds=${item.material_id}&from=generation`}>继续编辑</Link>
                    </div>
                  </article>
                ))}
              </div>
            ) : !busy && task.status !== 'FAILED' ? (
              <Empty description="还没有入库的图片" />
            ) : null}
            <div className="studio-footer-actions">
              {canGenerate ? (
                <Button icon={<RotateCcw size={14} />} onClick={() => retry.mutate(task.id)}>
                  使用相同参数重新生成
                </Button>
              ) : null}
              {canGenerate && (task.status === 'PENDING' || task.status === 'SUBMISSION_UNKNOWN') ? (
                <Button onClick={() => cancel.mutate(task.id)}>取消</Button>
              ) : null}
            </div>
          </>
        )}
      </section>
      <aside className="studio-pane studio-recent copilot-scroll">
        <div className="studio-title">近期任务</div>
        {(recent.data?.items ?? []).length === 0 ? (
          <Empty description="暂无任务" />
        ) : (
          recent.data?.items.map((item) => (
            <button
              key={item.id}
              type="button"
              className={`studio-recent-item ${activeId === item.id ? 'active' : ''}`}
              onClick={() => applyTask(item)}
            >
              <div className="studio-recent-thumb">
                {item.results[0] ? (
                  <ResultImage id={item.results[0].material_id} alt={item.prompt} />
                ) : (
                  <span>{STATUS_LABEL[item.status]}</span>
                )}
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
      </aside>
    </div>
  );
}
