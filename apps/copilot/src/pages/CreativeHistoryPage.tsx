import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Button, Empty, Input, Pagination, Select, message } from 'antd';
import { useEffect, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import {
  TERMINAL_CREATIVE,
  archiveGeneration,
  getGeneration,
  listGenerations,
  retryGeneration,
  type CreativeTask,
} from '@/api/creative';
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

const STATUS_LABEL: Record<string, string> = Object.fromEntries(
  STATUS_OPTIONS.map((item) => [item.value, item.label]),
);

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

function Thumb({ id }: { id: number }) {
  const tenantId = useCopilotStore((s) => s.tenantId);
  const query = useQuery({
    queryKey: ['tenant', tenantId, 'material-blob', id, 'preview'],
    queryFn: ({ signal }) => fetchMaterialBlob(id, 'preview', signal),
    staleTime: 5 * 60_000,
  });
  const url = useObjectUrl(query.data);
  if (!url) return <div className="history-thumb">…</div>;
  return <img className="history-thumb" src={url} alt="" />;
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
  const [status, setStatus] = useState<string>();
  const [taskType, setTaskType] = useState<string>();
  const [model, setModel] = useState<string>();
  const [keyword, setKeyword] = useState('');
  const [createdFrom, setCreatedFrom] = useState('');
  const [createdTo, setCreatedTo] = useState('');
  const [selectedId, setSelectedId] = useState<number | null>(null);

  const list = useQuery({
    queryKey: ['tenant', tenantId, 'creative-history', page, status, taskType, model, keyword, createdFrom, createdTo],
    queryFn: ({ signal }) =>
      listGenerations(
        {
          page,
          page_size: 10,
          status,
          task_type: taskType,
          model,
          q: keyword.trim() || undefined,
          created_from: createdFrom || undefined,
          created_to: createdTo ? `${createdTo}T23:59:59` : undefined,
        },
        signal,
      ),
    enabled: tenantId != null && canRead,
  });
  const detail = useQuery({
    queryKey: ['tenant', tenantId, 'creative-history-detail', selectedId],
    queryFn: ({ signal }) => getGeneration(selectedId!, signal),
    enabled: selectedId != null && canRead,
    refetchInterval: (query) => {
      const value = query.state.data?.status;
      if (!value || TERMINAL_CREATIVE.has(value)) return false;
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
    onError: (error: Error) => message.error(error.message),
  });
  const archive = useMutation({
    mutationFn: archiveGeneration,
    onSuccess: () => {
      setSelectedId(null);
      void queryClient.invalidateQueries({ queryKey: ['tenant', tenantId, 'creative'] });
      void queryClient.invalidateQueries({ queryKey: ['tenant', tenantId, 'creative-history'] });
      message.success('已从历史移除，素材仍保留');
    },
    onError: (error: Error) => message.error(error.message),
  });

  if (!canRead) {
    return (
      <div className="nv-page-body grid place-items-center">
        <Empty description="没有查看创作历史的权限" />
      </div>
    );
  }

  const selected: CreativeTask | undefined =
    detail.data ?? list.data?.items.find((item) => item.id === selectedId);

  return (
    <div className="nv-page history-page">
      <header className="nv-page-header">
        <div>
          <h1>创作历史</h1>
          <p>包含失败任务。删除历史不会删除已入库素材。</p>
        </div>
      </header>
      <div className="history-toolbar">
        <Input.Search
          allowClear
          placeholder="搜索提示词或失败原因"
          onSearch={(value) => {
            setKeyword(value);
            setPage(1);
          }}
          style={{ width: 280 }}
        />
        <Select
          allowClear
          placeholder="任务类型"
          options={[
            { value: 'IMAGE_GENERATION', label: '图片生成' },
            { value: 'IMAGE_EDIT', label: '图片编辑' },
          ]}
          value={taskType}
          onChange={(value) => {
            setTaskType(value);
            setPage(1);
          }}
          style={{ width: 140 }}
        />
        <Select
          allowClear
          placeholder="状态"
          options={STATUS_OPTIONS}
          value={status}
          onChange={(value) => {
            setStatus(value);
            setPage(1);
          }}
          style={{ width: 160 }}
        />
        <Select
          allowClear
          placeholder="模型"
          options={[
            { value: 'wan2.6-t2i', label: 'wan2.6-t2i' },
            { value: 'wan2.6-image', label: 'wan2.6-image' },
          ]}
          value={model}
          onChange={(value) => {
            setModel(value);
            setPage(1);
          }}
          style={{ width: 160 }}
        />
        <Input
          type="date"
          value={createdFrom}
          onChange={(event) => {
            setCreatedFrom(event.target.value);
            setPage(1);
          }}
          style={{ width: 150 }}
          aria-label="开始日期"
        />
        <Input
          type="date"
          value={createdTo}
          onChange={(event) => {
            setCreatedTo(event.target.value);
            setPage(1);
          }}
          style={{ width: 150 }}
          aria-label="结束日期"
        />
      </div>
      <div className="history-body">
        <div className="history-list copilot-scroll">
          {list.isError ? (
            <Empty description={list.error instanceof Error ? list.error.message : '加载失败'} />
          ) : (list.data?.items ?? []).length === 0 ? (
            <Empty description="还没有创作记录" />
          ) : (
            list.data?.items.map((item) => (
              <button
                key={item.id}
                type="button"
                className={`history-row ${selectedId === item.id ? 'active' : ''}`}
                onClick={() => setSelectedId(item.id)}
              >
                {item.results[0] ? <Thumb id={item.results[0].material_id} /> : <div className="history-thumb" />}
                <div className="min-w-0">
                  <div className="truncate">{item.prompt}</div>
                  <div className="history-meta">
                    {STATUS_LABEL[item.status] ?? item.status} · {item.model} ·{' '}
                    {new Date(item.created_at).toLocaleString()}
                  </div>
                </div>
              </button>
            ))
          )}
          <Pagination
            size="small"
            current={page}
            pageSize={10}
            total={list.data?.total ?? 0}
            onChange={setPage}
            showSizeChanger={false}
          />
        </div>
        <aside className="history-detail copilot-scroll">
          {!selected ? (
            <Empty description="选择一条记录" />
          ) : (
            <>
              <h2>{STATUS_LABEL[selected.status] ?? selected.status}</h2>
              <p>{selected.prompt}</p>
              {selected.negative_prompt ? <p>反向：{selected.negative_prompt}</p> : null}
              <dl className="history-dl">
                <dt>类型</dt>
                <dd>{selected.task_type === 'IMAGE_EDIT' ? '图片编辑' : '图片生成'}</dd>
                <dt>模型</dt>
                <dd>{selected.model}</dd>
                <dt>尺寸</dt>
                <dd>{selected.parameters.size ?? '-'}</dd>
                <dt>数量</dt>
                <dd>
                  {selected.results.length} / {selected.expected_count}
                </dd>
                <dt>耗时</dt>
                <dd>{selected.duration_ms != null ? `${Math.round(selected.duration_ms / 1000)}s` : '-'}</dd>
                <dt>Trace</dt>
                <dd className="break-all">{selected.trace_id ?? '-'}</dd>
                <dt>供应商请求</dt>
                <dd className="break-all">{selected.provider_request_id ?? '-'}</dd>
              </dl>
              {selected.error_message ? <p className="studio-error">{selected.error_message}</p> : null}
              {(selected.inputs ?? []).length ? (
                <div className="studio-results">
                  {selected.inputs!.map((item) => (
                    <article key={`${item.material_id}-${item.input_index}`} className="studio-result">
                      <Thumb id={item.material_id} />
                      <span>
                        {item.input_role === 'PRIMARY' ? '主图' : `参考 ${item.input_index + 1}`}
                      </span>
                    </article>
                  ))}
                </div>
              ) : null}
              <div className="studio-results">
                {selected.results.map((item) => (
                  <article key={item.material_id} className="studio-result">
                    <Thumb id={item.material_id} />
                    <Link to="/materials">素材 #{item.material_id}</Link>
                  </article>
                ))}
              </div>
              <div className="studio-footer-actions">
                {canGenerate || (identity.data?.permissions ?? []).includes('copilot:creative:edit') ? (
                  <Button onClick={() => retry.mutate(selected.id)}>
                    {selected.task_type === 'IMAGE_EDIT' ? '重新编辑' : '使用原参数重新生成'}
                  </Button>
                ) : null}
                {selected.task_type === 'IMAGE_EDIT' && selected.results[0] ? (
                  <Button onClick={() => navigate(`/image-editing?materialIds=${selected.results[0].material_id}`)}>
                    查看素材版本
                  </Button>
                ) : null}
                {canGenerate ? (
                  <Button onClick={() => archive.mutate(selected.id)}>从历史移除</Button>
                ) : null}
              </div>
            </>
          )}
        </aside>
      </div>
    </div>
  );
}
