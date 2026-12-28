import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  Alert,
  App,
  Button,
  Card,
  Checkbox,
  Descriptions,
  Drawer,
  Empty,
  Select,
  Spin,
  Table,
  Tag,
} from 'antd';
import { useState } from 'react';
import { useNavigate, useParams } from 'react-router-dom';
import {
  cancelEvalJob,
  createEvalJob,
  getEvalCase,
  getEvalJob,
  getEvalJobs,
  getEvalOverview,
  getEvalTargets,
  getMe,
  rescoreEvalJob,
  syncEvalTargets,
  type EvalCase,
  type EvalJob,
} from '@/api/platform';
import { useFilterStore } from '@/stores/filter-store';

const MODE_OPTIONS = [
  { label: 'REPLAY 重评历史证据', value: 'REPLAY' },
  { label: 'LIVE 真实调用源服务', value: 'LIVE' },
  { label: 'E2E 完整业务链路', value: 'END_TO_END' },
  { label: 'MOCK 模拟（不可作能力报告）', value: 'MOCK' },
];

function passRateText(job?: EvalJob | null) {
  if (!job) return '-';
  const report = job.engine_report || {};
  const rate = report.pass_rate;
  if (typeof rate !== 'number') return '-';
  const applicable = report.applicable_cases;
  return `${Math.round(rate * 100)}%${typeof applicable === 'number' ? ` / ${applicable} 有效样本` : ''}`;
}

function durationText(job?: EvalJob | null) {
  if (!job?.started_at || !job.finished_at) return '-';
  const ms = new Date(job.finished_at).getTime() - new Date(job.started_at).getTime();
  if (!Number.isFinite(ms) || ms < 0) return '-';
  if (ms < 1000) return `${ms} ms`;
  return `${(ms / 1000).toFixed(1)} s`;
}

function usageText(job?: EvalJob | null) {
  const usage = job?.actual_usage || {};
  const tokens = usage.input_tokens ?? usage.total_tokens;
  const cost = usage.estimated_cost ?? usage.cost;
  const parts: string[] = [];
  if (tokens != null) parts.push(`token ${String(tokens)}`);
  if (cost != null) parts.push(`成本 ${String(cost)}`);
  return parts.length ? parts.join(' · ') : '-';
}

function statusColor(status?: string) {
  if (status === 'SUCCESS' || status === 'PASSED' || status === 'PASS') return 'green';
  if (status === 'FAILED' || status === 'FAIL') return 'red';
  if (status === 'SKIPPED') return 'default';
  if (status === 'ERROR') return 'orange';
  if (status === 'RUNNING' || status === 'QUEUED') return 'blue';
  return 'default';
}

export function EvalOverviewPage() {
  const tenantId = useFilterStore((s) => s.tenantId);
  const query = useQuery({ queryKey: ['eval-overview', tenantId], queryFn: getEvalOverview });
  const jobs = (query.data?.recent_jobs as Array<Record<string, string>>) ?? [];
  return (
    <section className="nv-page">
      <header className="nv-page-header">
        <div>
          <h1>评测概览</h1>
          <p>对象 {String(query.data?.target_count ?? 0)}，任务 {String(query.data?.job_count ?? 0)}</p>
        </div>
      </header>
      <Card title="最近任务" className="nv-page-section">
      {query.error ? (
        <Alert type="error" showIcon title={(query.error as Error).message} />
      ) : query.isLoading ? (
        <div className="nv-page-loading">
          <Spin />
        </div>
      ) : jobs.length === 0 ? (
        <Empty description="还没有评测任务" />
      ) : (
        <Table
          size="middle"
          scroll={{ x: 640 }}
          rowKey="id"
          dataSource={jobs}
          columns={[
            { title: 'ID', dataIndex: 'id' },
            { title: '状态', dataIndex: 'status' },
            { title: '模式', dataIndex: 'execution_kind' },
            { title: '服务', dataIndex: 'source_service' },
          ]}
        />
      )}
      </Card>
    </section>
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
  const [executionKind, setExecutionKind] = useState('REPLAY');
  const [coverageScope, setCoverageScope] = useState('SOURCE');
  const [enableJudge, setEnableJudge] = useState(false);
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
      createEvalJob({
        target_id,
        execution_kind: executionKind,
        coverage_scope: executionKind === 'END_TO_END' ? 'E2E' : coverageScope,
        enable_judge: enableJudge,
        idempotency_key: `ui-${target_id}-${Date.now()}`,
      }),
    onSuccess: (job) => {
      message.success(
        executionKind === 'MOCK'
          ? '已创建 MOCK 任务，结果不得作为真实模型能力报告'
          : executionKind === 'REPLAY'
            ? '已创建重评任务：不会重新执行 Agent'
            : '已创建真实评测任务',
      );
      navigate(`/eval/jobs/${job.id}`);
    },
    onError: (error: Error) => message.error(error.message),
  });
  return (
    <section className="nv-page">
      <header className="nv-page-header">
        <div>
          <h1>对象与任务</h1>
          <p>LIVE 表示真实运行，E2E 表示覆盖范围，二者不是互斥。REPLAY 只重新打分，不会重跑 Agent。</p>
        </div>
      </header>
      <Alert
        type="info"
        showIcon
        message="写操作默认禁止。创建任务时请先选择运行模式、覆盖范围与是否启用 LLM 裁判。"
      />
      <Card title="执行选项" size="small" className="nv-page-section">
        <div className="nv-toolbar">
            <Select style={{ width: 224 }} value={executionKind} options={MODE_OPTIONS} onChange={setExecutionKind} />
            <Select
              style={{ width: 160 }}
              value={executionKind === 'END_TO_END' ? 'E2E' : coverageScope}
              disabled={executionKind === 'END_TO_END'}
              options={[
                { label: 'SOURCE 源评测入口', value: 'SOURCE' },
                { label: 'E2E 完整链路', value: 'E2E' },
              ]}
              onChange={setCoverageScope}
            />
            <Checkbox checked={enableJudge} onChange={(e) => setEnableJudge(e.target.checked)}>
              LLM 裁判
            </Checkbox>
            {me.data?.platform_role === 'ADMIN' ? (
              <Button type="primary" loading={sync.isPending} onClick={() => sync.mutate()}>
                从源服务同步
              </Button>
            ) : null}
        </div>
      </Card>
      <Card title="评测对象及数据集" className="nv-page-section">
        {targets.isLoading ? (
          <div className="nv-page-loading">
            <Spin />
          </div>
        ) : (
        <Table
          size="middle"
          scroll={{ x: 860 }}
          rowKey="id"
          dataSource={targets.data ?? []}
          columns={[
            { title: '名称', dataIndex: 'display_name' },
            { title: '类型', dataIndex: 'target_type' },
            { title: '服务', dataIndex: 'source_service' },
            { title: '数据集版本', dataIndex: 'current_version' },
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
        )}
      </Card>
      <Card title="评测任务列表" className="nv-page-section">
        <Table
          size="middle"
          scroll={{ x: 1100 }}
          rowKey="id"
          dataSource={jobs.data?.items ?? []}
          onRow={(row) => ({ onClick: () => navigate(`/eval/jobs/${row.id}`) })}
          columns={[
            { title: '任务', dataIndex: 'id', render: (id: number) => `#${id}` },
            { title: '服务', dataIndex: 'source_service' },
            { title: '模式', dataIndex: 'execution_kind' },
            { title: '覆盖', dataIndex: 'coverage_scope' },
            { title: '状态', dataIndex: 'status', render: (v: string) => <Tag color={statusColor(v)}>{v}</Tag> },
            {
              title: '样本',
              render: (_, row) => {
                const report = row.engine_report || {};
                return report.case_count != null ? String(report.case_count) : '-';
              },
            },
            { title: '通过率', render: (_, row) => passRateText(row) },
            { title: '耗时', render: (_, row) => durationText(row) },
            { title: 'Token/成本', render: (_, row) => usageText(row) },
            { title: '创建时间', dataIndex: 'created_at' },
          ]}
        />
      </Card>
    </section>
  );
}

export function EvalJobDetailPage() {
  const { id } = useParams();
  const navigate = useNavigate();
  const { message } = App.useApp();
  const client = useQueryClient();
  const tenantId = useFilterStore((s) => s.tenantId);
  const me = useQuery({ queryKey: ['platform-me'], queryFn: getMe });
  const [caseId, setCaseId] = useState<number>();
  const query = useQuery({
    queryKey: ['eval-job', id, tenantId],
    queryFn: () => getEvalJob(Number(id)),
    refetchInterval: 4000,
  });
  const caseQuery = useQuery({
    queryKey: ['eval-case', id, caseId],
    queryFn: () => getEvalCase(Number(id), caseId!),
    enabled: caseId != null,
  });
  const cancel = useMutation({
    mutationFn: () => cancelEvalJob(Number(id)),
    onSuccess: () => {
      message.success('已取消');
      void client.invalidateQueries({ queryKey: ['eval-job', id] });
    },
    onError: (error: Error) => message.error(error.message),
  });
  const rescore = useMutation({
    mutationFn: () => rescoreEvalJob(Number(id)),
    onSuccess: (job) => {
      message.success('已创建重评任务（不重新执行 Agent）');
      navigate(`/eval/jobs/${job.id}`);
    },
    onError: (error: Error) => message.error(error.message),
  });
  const job = query.data?.job;
  const failed = query.data?.failed_cases ?? [];
  const cases = query.data?.cases ?? [];
  const report = (query.data?.engine_report || job?.engine_report || {}) as Record<string, unknown>;
  const dimensions = (report.dimensions as Record<string, Record<string, unknown>>) || {};
  const latency = (report.latency as Record<string, unknown>) || {};
  const evaluators = query.data?.evaluators ?? [];
  const mock = job?.execution_kind === 'MOCK';
  return (
    <section className="nv-page">
      <header className="nv-page-header">
        <div>
          <h1>评测任务 #{job?.id ?? id}</h1>
          <p>查看维度通过率、失败样本与评估器明细。MOCK 结果不得作为真实模型能力报告。</p>
        </div>
      </header>
      {query.error ? (
        <Alert type="error" showIcon title={(query.error as Error).message} />
      ) : query.isLoading ? (
        <Card className="nv-page-section">
          <div className="nv-page-loading">
            <Spin />
          </div>
        </Card>
      ) : (
        <>
      {mock ? (
        <Alert type="warning" showIcon message="MOCK 结果不得作为真实模型能力报告。" />
      ) : job?.execution_kind === 'REPLAY' || job?.replay_of_job_id ? (
        <Alert type="info" showIcon message="REPLAY / 重评只重新执行评估器，没有重新执行 Agent。" />
      ) : (
        <Alert type="success" showIcon message="LIVE 表示源服务真实执行。E2E 表示覆盖完整业务链路。写工具默认禁止。" />
      )}
      <Card
        title="任务摘要"
        className="nv-page-section"
        extra={
          <div className="nv-actions">
            {me.data?.platform_role === 'ADMIN' && job?.status && ['SUCCESS', 'FAILED', 'PARTIAL'].includes(job.status) ? (
              <Button loading={rescore.isPending} onClick={() => rescore.mutate()}>
                重评（不重跑 Agent）
              </Button>
            ) : null}
            {me.data?.platform_role === 'ADMIN' && job?.status && ['QUEUED', 'RUNNING'].includes(job.status) ? (
              <Button danger loading={cancel.isPending} onClick={() => cancel.mutate()}>
                取消任务
              </Button>
            ) : null}
          </div>
        }
      >
        <Descriptions column={2}>
          <Descriptions.Item label="状态">
            <Tag color={statusColor(job?.status)}>{job?.status}</Tag>
          </Descriptions.Item>
          <Descriptions.Item label="结果分类">{job?.result_class || query.data?.result_class || '-'}</Descriptions.Item>
          <Descriptions.Item label="服务">{job?.source_service}</Descriptions.Item>
          <Descriptions.Item label="运行模式">{job?.execution_kind}</Descriptions.Item>
          <Descriptions.Item label="覆盖范围">{job?.coverage_scope || query.data?.coverage_scope}</Descriptions.Item>
          <Descriptions.Item label="源 Run">{job?.source_run_id ?? '-'}</Descriptions.Item>
          <Descriptions.Item label="质量门禁">{job?.gate_status || 'PENDING'}</Descriptions.Item>
          <Descriptions.Item label="触发">{job?.trigger_kind || 'MANUAL'}</Descriptions.Item>
          <Descriptions.Item label="流量标记">{job?.traffic_mark || '-'}</Descriptions.Item>
          <Descriptions.Item label="通过率">{passRateText(job)}</Descriptions.Item>
          <Descriptions.Item label="耗时">{durationText(job)}</Descriptions.Item>
          <Descriptions.Item label="Token/成本">{usageText(job)}</Descriptions.Item>
          <Descriptions.Item label="错误" span={2}>
            {job?.error_message || '-'}
          </Descriptions.Item>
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
          SKIPPED/ERROR 不计入通过率。安全硬失败一票否决。估算消耗不得当作账单。
        </p>
      </Card>
      <Card title="各评测维度" className="nv-page-section">
        {Object.keys(dimensions).length === 0 ? (
          <Empty description="任务完成后才会汇总维度通过率" />
        ) : (
          <Table
            rowKey="evaluator"
            pagination={false}
            size="small"
            dataSource={['deterministic', 'agent_trace', 'rag', 'security', 'performance', 'llm_judge']
              .filter((evaluator) => evaluator in dimensions)
              .concat(Object.keys(dimensions).filter((evaluator) => !['deterministic', 'agent_trace', 'rag', 'security', 'performance', 'llm_judge'].includes(evaluator)))
              .map((evaluator) => ({ evaluator, ...(dimensions[evaluator] || {}) }))}
            columns={[
              { title: '评估器', dataIndex: 'evaluator' },
              {
                title: '通过率',
                dataIndex: 'pass_rate',
                render: (v: number | null, row: Record<string, unknown>) =>
                  typeof v === 'number' ? `${Math.round(v * 100)}% / ${String(row.applicable ?? 0)} 有效` : '不可计算',
              },
              { title: '通过', dataIndex: 'pass' },
              { title: '失败', dataIndex: 'fail' },
              { title: '跳过', dataIndex: 'skipped' },
              { title: '评估器异常', dataIndex: 'error' },
            ]}
          />
        )}
        <p className="mt-2 text-xs text-[color:var(--nv-text-secondary)]">
          时延 P50 {String(latency.p50_ms ?? '-')} · P95 {String(latency.p95_ms ?? '-')} · P99 {String(latency.p99_ms ?? '-')} ·
          有效样本 {String(latency.sample_size ?? 0)}
        </p>
      </Card>
      <Card title="失败样本" className="nv-page-section">
        {failed.length === 0 ? (
          <Empty description="没有失败样本，或任务仍在运行" />
        ) : (
          <Table
            rowKey="id"
            dataSource={failed}
            onRow={(row) => ({ onClick: () => setCaseId(row.id) })}
            columns={[
              { title: 'Case', dataIndex: 'source_case_id' },
              { title: '失败分类', dataIndex: 'failure_class' },
              { title: '判定', dataIndex: 'judge_type' },
              { title: '归因', dataIndex: 'attribution_code' },
              { title: '原因', dataIndex: 'failure_reason' },
              {
                title: '硬失败',
                dataIndex: 'hard_failed',
                render: (v: boolean) => (v ? <Tag color="red">是</Tag> : '否'),
              },
            ]}
          />
        )}
      </Card>
      <Card title="样本级结果" className="nv-page-section">
        <Table
          rowKey="id"
          dataSource={cases}
          onRow={(row) => ({ onClick: () => setCaseId(row.id) })}
          columns={[
            { title: 'Case', dataIndex: 'source_case_id' },
            { title: '状态', dataIndex: 'status', render: (v: string) => <Tag color={statusColor(v)}>{v}</Tag> },
            { title: '失败分类', dataIndex: 'failure_class' },
            { title: '判定类型', dataIndex: 'judge_type' },
            {
              title: 'Trace',
              dataIndex: 'trace_id',
              render: (v: string | null, row: EvalCase) =>
                v ? (
                  <a
                    onClick={(e) => {
                      e.stopPropagation();
                      navigate(`/data/traces/${job?.source_service}/${job?.tenant_id}/${encodeURIComponent(v)}`);
                    }}
                  >
                    {v}
                  </a>
                ) : (
                  '-'
                ),
            },
          ]}
        />
      </Card>
      {evaluators.length > 0 ? (
        <Card title="评估器明细" className="nv-page-section">
          <Table
            rowKey={(row) => `${row.case_result_id}-${row.evaluator_key}`}
            dataSource={evaluators}
            columns={[
              { title: '样本结果 ID', dataIndex: 'case_result_id' },
              { title: '评估器', dataIndex: 'evaluator_key' },
              { title: '类型', dataIndex: 'evaluator_type' },
              { title: '版本', dataIndex: 'rule_version' },
              {
                title: '状态',
                dataIndex: 'status',
                render: (v: string) => <Tag color={statusColor(v)}>{v}</Tag>,
              },
              { title: '分数', dataIndex: 'score', render: (v: number | null) => (v == null ? '-' : Number(v).toFixed(2)) },
              { title: '原因', dataIndex: 'reason', render: (v: string | null) => v || '-' },
            ]}
          />
        </Card>
      ) : null}
      <Drawer width={720} title={`样本 #${caseId ?? ''}`} open={caseId != null} onClose={() => setCaseId(undefined)}>
        <div className="nv-dialog-stack">
        {caseQuery.isLoading ? (
          <Spin />
        ) : caseQuery.error ? (
          <Alert type="error" message={(caseQuery.error as Error).message} />
        ) : caseQuery.data ? (
          <CaseDetailView data={caseQuery.data} sourceService={job?.source_service} tenantId={job?.tenant_id} />
        ) : (
          <Empty />
        )}
        </div>
      </Drawer>
        </>
      )}
    </section>
  );
}

function CaseDetailView({
  data,
  sourceService,
  tenantId,
}: {
  data: Record<string, unknown>;
  sourceService?: string;
  tenantId?: number;
}) {
  const navigate = useNavigate();
  const expected = (data.expected as Record<string, unknown>) || {};
  const actual = (data.actual as Record<string, unknown>) || {};
  const evaluators = (data.evaluators as Array<Record<string, unknown>>) || [];
  const traceId = data.trace_id ? String(data.trace_id) : '';
  return (
    <div className="nv-stack">
      <Descriptions column={1} size="small">
        <Descriptions.Item label="用户问题">{String(data.question || actual.question || '-')}</Descriptions.Item>
        <Descriptions.Item label="期望">{JSON.stringify(expected)}</Descriptions.Item>
        <Descriptions.Item label="实际回答">{String(actual.answer || '-')}</Descriptions.Item>
        <Descriptions.Item label="实际工具">{JSON.stringify(actual.tool_calls || actual.tools || [])}</Descriptions.Item>
        <Descriptions.Item label="失败分类">{String(data.failure_class || '-')}</Descriptions.Item>
        <Descriptions.Item label="失败原因">{String(data.failure_reason || '-')}</Descriptions.Item>
        <Descriptions.Item label="说明">{String(data.note || '')}</Descriptions.Item>
      </Descriptions>
      {traceId && sourceService && tenantId ? (
        <Button
          type="link"
          onClick={() => navigate(`/data/traces/${sourceService}/${tenantId}/${encodeURIComponent(traceId)}`)}
        >
          打开 Trace {traceId}
        </Button>
      ) : null}
      <Table
        rowKey={(row) => String(row.evaluator_key)}
        pagination={false}
        dataSource={evaluators}
        columns={[
          { title: '评估器', dataIndex: 'evaluator_key' },
          { title: '状态', dataIndex: 'status', render: (v: string) => <Tag color={statusColor(v)}>{v}</Tag> },
          { title: '分数', dataIndex: 'score', render: (v: number | null) => (v == null ? '-' : Number(v).toFixed(2)) },
          { title: '原因', dataIndex: 'reason', render: (v: string | null) => v || '-' },
        ]}
      />
      {actual.judge ? (
        <Card size="small" title="裁判模型评价（主观，不是客观事实）">
          <pre className="overflow-auto text-xs">{JSON.stringify(actual.judge, null, 2)}</pre>
        </Card>
      ) : null}
    </div>
  );
}