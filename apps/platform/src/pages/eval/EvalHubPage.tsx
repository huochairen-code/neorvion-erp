import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { App, Button, Card, Descriptions, Empty, Spin, Table, Tag } from 'antd';
import { useNavigate, useParams } from 'react-router-dom';
import {
  cancelEvalJob,
  createEvalJob,
  getEvalJob,
  getEvalJobs,
  getEvalOverview,
  getEvalTargets,
  getMe,
  syncEvalTargets,
} from '@/api/platform';
import { useFilterStore } from '@/stores/filter-store';

export function EvalOverviewPage() {
  const tenantId = useFilterStore((s) => s.tenantId);
  const query = useQuery({ queryKey: ['eval-overview', tenantId], queryFn: getEvalOverview });
  if (query.isLoading) return <Spin />;
  if (query.error) return <Card>加载失败：{(query.error as Error).message}</Card>;
  const jobs = (query.data?.recent_jobs as Array<Record<string, string>>) ?? [];
  return (
    <Card title="评测概览">
      <p>对象 {String(query.data?.target_count ?? 0)}，任务 {String(query.data?.job_count ?? 0)}</p>
      {jobs.length === 0 ? <Empty description="还没有评测任务" /> : <Table rowKey="id" dataSource={jobs} columns={[{ title: 'ID', dataIndex: 'id' }, { title: '状态', dataIndex: 'status' }, { title: '服务', dataIndex: 'source_service' }]} />}
    </Card>
  );
}

export function EvalTargetsPage() {
  const { message } = App.useApp();
  const client = useQueryClient();
  const navigate = useNavigate();
  const tenantId = useFilterStore((s) => s.tenantId);
  const me = useQuery({ queryKey: ['platform-me'], queryFn: getMe });
  const targets = useQuery({ queryKey: ['eval-targets', tenantId], queryFn: getEvalTargets });
  const jobs = useQuery({ queryKey: ['eval-jobs', tenantId], queryFn: () => getEvalJobs() });
  const sync = useMutation({
    mutationFn: syncEvalTargets,
    onSuccess: (data) => {
      message.success(`已同步 ${data.synced} 个对象`);
      void client.invalidateQueries({ queryKey: ['eval-targets'] });
    },
    onError: (error: Error) => message.error(error.message),
  });
  const create = useMutation({
    mutationFn: (target_id: number) =>
      createEvalJob({ target_id, execution_kind: 'REPLAY', idempotency_key: `ui-${target_id}-${Date.now()}` }),
    onSuccess: (job) => {
      message.success('已创建评测任务');
      navigate(`/eval/jobs/${job.id}`);
    },
    onError: (error: Error) => message.error(error.message),
  });
  if (targets.isLoading) return <Spin />;
  return (
    <div className="space-y-4">
      <Card
        title="评测对象及数据集"
        extra={
          me.data?.platform_role === 'ADMIN' ? (
            <Button type="primary" loading={sync.isPending} onClick={() => sync.mutate()}>
              从源服务同步
            </Button>
          ) : null
        }
      >
        <Table
          rowKey="id"
          dataSource={targets.data ?? []}
          columns={[
            { title: '名称', dataIndex: 'display_name' },
            { title: '类型', dataIndex: 'target_type' },
            { title: '服务', dataIndex: 'source_service' },
            { title: '租户', dataIndex: 'tenant_id' },
            {
              title: '操作',
              render: (_, row) =>
                me.data?.platform_role === 'ADMIN' ? (
                  <Button type="link" onClick={() => create.mutate(row.id)}>
                    创建并执行
                  </Button>
                ) : (
                  '只读'
                ),
            },
          ]}
        />
      </Card>
      <Card title="运行记录">
        <Table
          rowKey="id"
          dataSource={jobs.data?.items ?? []}
          onRow={(row) => ({ onClick: () => navigate(`/eval/jobs/${row.id}`) })}
          columns={[
            { title: 'ID', dataIndex: 'id' },
            { title: '服务', dataIndex: 'source_service' },
            { title: '状态', dataIndex: 'status', render: (v: string) => <Tag>{v}</Tag> },
            { title: '源 Run', dataIndex: 'source_run_id' },
            { title: '创建时间', dataIndex: 'created_at' },
          ]}
        />
      </Card>
    </div>
  );
}

export function EvalJobDetailPage() {
  const { id } = useParams();
  const navigate = useNavigate();
  const { message } = App.useApp();
  const client = useQueryClient();
  const tenantId = useFilterStore((s) => s.tenantId);
  const me = useQuery({ queryKey: ['platform-me'], queryFn: getMe });
  const query = useQuery({
    queryKey: ['eval-job', id, tenantId],
    queryFn: () => getEvalJob(Number(id)),
    refetchInterval: 4000,
  });
  const cancel = useMutation({
    mutationFn: () => cancelEvalJob(Number(id)),
    onSuccess: () => {
      message.success('已取消');
      void client.invalidateQueries({ queryKey: ['eval-job', id] });
    },
    onError: (error: Error) => message.error(error.message),
  });
  if (query.isLoading) return <Spin />;
  if (query.error) return <Card>加载失败：{(query.error as Error).message}</Card>;
  const job = query.data?.job;
  const failed = query.data?.failed_cases ?? [];
  const cases = query.data?.cases ?? [];
  return (
    <div className="space-y-4">
      <Card
        title={`评测任务 #${job?.id}`}
        extra={
          me.data?.platform_role === 'ADMIN' && job?.status && ['QUEUED', 'RUNNING'].includes(job.status) ? (
            <Button danger loading={cancel.isPending} onClick={() => cancel.mutate()}>
              取消任务
            </Button>
          ) : null
        }
      >
        <Descriptions column={2}>
          <Descriptions.Item label="状态">{job?.status}</Descriptions.Item>
          <Descriptions.Item label="服务">{job?.source_service}</Descriptions.Item>
          <Descriptions.Item label="源 Run">{job?.source_run_id ?? '-'}</Descriptions.Item>
          <Descriptions.Item label="质量门禁">{job?.gate_status || 'PENDING'}</Descriptions.Item>
          <Descriptions.Item label="触发">{job?.trigger_kind || 'MANUAL'}</Descriptions.Item>
          <Descriptions.Item label="错误">{job?.error_message || '-'}</Descriptions.Item>
        </Descriptions>
        {((query.data?.related_traces as Array<Record<string, unknown>>) ?? []).length > 0 ? (
          <p className="mt-2 text-sm">
            关联 Trace：
            {((query.data?.related_traces as Array<Record<string, unknown>>) ?? []).map((row) => (
              <a
                key={String(row.trace_id)}
                className="ml-2"
                onClick={() =>
                  navigate(
                    `/data/traces/${row.source_service}/${row.tenant_id}/${encodeURIComponent(String(row.trace_id))}`,
                  )
                }
              >
                {String(row.trace_id)}
              </a>
            ))}
          </p>
        ) : (
          <p className="mt-2 text-xs text-[color:var(--nv-text-secondary)]">
            {String(query.data?.trace_note || '没有可跳转的评测 Trace。OTel 只作调查证据，不替代评测结论。')}
          </p>
        )}
        <p className="mt-2 text-xs text-[color:var(--nv-text-secondary)]">
          估算消耗不得当作账单。actual_usage 来自源评测结果。
        </p>
        <pre className="mt-3 overflow-auto text-xs">{JSON.stringify(job?.summary_metrics, null, 2)}</pre>
      </Card>
      <Card title="失败样本">
        {failed.length === 0 ? (
          <Empty description="没有失败样本，或任务仍在运行" />
        ) : (
          <Table
            rowKey="id"
            dataSource={failed}
            columns={[
              { title: 'Case', dataIndex: 'source_case_id' },
              { title: '判定', dataIndex: 'judge_type' },
              { title: '归因', dataIndex: 'attribution_code' },
              { title: '原因', dataIndex: 'failure_reason' },
              { title: '预期', dataIndex: 'expected', render: (v) => <pre className="text-xs">{JSON.stringify(v)}</pre> },
              { title: '实际', dataIndex: 'actual', render: (v) => <pre className="text-xs">{JSON.stringify(v)}</pre> },
            ]}
          />
        )}
      </Card>
      <Card title="全部结果">
        <Table
          rowKey="id"
          dataSource={cases}
          columns={[
            { title: 'Case', dataIndex: 'source_case_id' },
            { title: '状态', dataIndex: 'status' },
            { title: '判定类型', dataIndex: 'judge_type' },
          ]}
        />
      </Card>
    </div>
  );
}
