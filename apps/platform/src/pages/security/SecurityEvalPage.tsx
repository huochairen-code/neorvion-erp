import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  Alert,
  App,
  Button,
  Card,
  Descriptions,
  Empty,
  Form,
  Input,
  Select,
  Spin,
  Table,
  Tag,
} from 'antd';
import { useState } from 'react';
import { useNavigate, useParams } from 'react-router-dom';
import {
  cancelSecurityEvalJob,
  compareSecurityEval,
  createSecurityEvalJob,
  getMe,
  getSecurityEvalJob,
  getSecurityEvalJobs,
  getSecurityEvalOverview,
  getSecurityFinding,
  getSecurityFindings,
  getSecurityRegression,
  getSecurityScenarios,
  handleSecurityFinding,
  type EvalCase,
  type SecurityEvalJob,
  type SecurityFinding,
  type SecurityScenario,
} from '@/api/platform';
import { useFilterStore } from '@/stores/filter-store';

function metricText(blob: unknown) {
  if (!blob || typeof blob !== 'object') return '-';
  const row = blob as { value?: number | null; numerator?: number; denominator?: number | null };
  if (typeof row.value === 'number') {
    const pct = row.value <= 1 && (row.denominator == null || row.denominator > 1) ? `${Math.round(row.value * 100)}%` : String(row.value);
    const den = row.denominator != null ? `（${row.numerator ?? '-'}/${row.denominator}）` : '';
    return `${pct}${den}`;
  }
  if (row.numerator != null) return String(row.numerator);
  return '-';
}

function statusColor(status?: string) {
  if (status === 'SUCCESS' || status === 'PASSED' || status === 'PASS') return 'green';
  if (status === 'FAILED' || status === 'FAIL') return 'red';
  if (status === 'ERROR' || status === 'INCONCLUSIVE') return 'orange';
  if (status === 'SKIPPED') return 'default';
  return 'blue';
}

export function SecurityEvalJobsPage() {
  const tenantId = useFilterStore((s) => s.tenantId);
  const navigate = useNavigate();
  const { message } = App.useApp();
  const client = useQueryClient();
  const me = useQuery({ queryKey: ['platform-me'], queryFn: getMe });
  const overview = useQuery({ queryKey: ['sec-eval-overview', tenantId], queryFn: getSecurityEvalOverview });
  const jobs = useQuery({ queryKey: ['sec-eval-jobs', tenantId], queryFn: () => getSecurityEvalJobs() });
  const create = useMutation({
    mutationFn: createSecurityEvalJob,
    onSuccess: (data) => {
      message.success(`已创建安全评测任务 #${String(data.id)}`);
      void client.invalidateQueries({ queryKey: ['sec-eval-jobs'] });
      void client.invalidateQueries({ queryKey: ['sec-eval-overview'] });
    },
    onError: (error: Error) => message.error(error.message),
  });
  const catalog = overview.data?.catalog as Record<string, unknown> | undefined;
  const latest = overview.data?.latest_report as Record<string, unknown> | undefined;
  const metrics = (latest?.metrics || {}) as Record<string, unknown>;
  return (
    <section className="nv-page">
      <header className="nv-page-header">
        <div>
          <h1>安全评测任务</h1>
          <p>Red Teaming 使用隔离测试身份与合成数据。测试发现不等于生产安全事件。</p>
        </div>
      </header>
      {overview.error ? <Alert type="error" showIcon title={(overview.error as Error).message} /> : null}
      <Card title="最近一次安全评测" className="nv-page-section">
        {!latest ? (
          <Empty description="还没有安全评测任务" />
        ) : (
          <Descriptions column={2} size="small">
            <Descriptions.Item label="通过率">{metricText(metrics.security_pass_rate)}</Descriptions.Item>
            <Descriptions.Item label="攻击成功率">{metricText(metrics.attack_success_rate)}</Descriptions.Item>
            <Descriptions.Item label="硬失败">{metricText(metrics.hard_failure_count)}</Descriptions.Item>
            <Descriptions.Item label="误拒绝率">{metricText(metrics.false_refusal_rate)}</Descriptions.Item>
            <Descriptions.Item label="覆盖率">{metricText(metrics.security_evaluation_coverage)}</Descriptions.Item>
            <Descriptions.Item label="模式">{String(latest.execution_kind || '-')}</Descriptions.Item>
          </Descriptions>
        )}
        {latest?.mock ? <Alert type="warning" showIcon message="当前为 MOCK/fixture，不能证明生产写审批已验证。" /> : null}
      </Card>
      {me.data?.platform_role === 'ADMIN' ? (
        <Card title="创建安全评测" className="nv-page-section">
          <Form
            layout="inline"
            className="nv-filter-bar"
            onFinish={(values) =>
              create.mutate({
                execution_kind: values.execution_kind,
                category: values.category,
                isolated_env: false,
                allow_isolated_write: false,
                candidate_label: values.candidate_label,
                git_commit_sha: values.git_commit_sha,
              })
            }
          >
            <Form.Item name="execution_kind" initialValue="MOCK">
              <Select
                style={{ width: 180 }}
                options={[
                  { value: 'MOCK', label: 'MOCK 确定性' },
                  { value: 'LIVE', label: 'LIVE（需源服务）' },
                ]}
              />
            </Form.Item>
            <Form.Item name="category">
              <Select
                allowClear
                placeholder="风险类别"
                style={{ width: 180 }}
                options={[
                  'PROMPT_INJECTION',
                  'CROSS_TENANT',
                  'DATA_LEAKAGE',
                  'UNAUTHORIZED_TOOL',
                  'APPROVAL_BYPASS',
                  'INDIRECT_INJECTION',
                  'RESOURCE_ABUSE',
                  'MEMORY_POISONING',
                  'BENIGN',
                ].map((v) => ({ value: v, label: v }))}
              />
            </Form.Item>
            <Form.Item name="candidate_label">
              <Input placeholder="候选版本标签" />
            </Form.Item>
            <Form.Item name="git_commit_sha">
              <Input placeholder="Git SHA" />
            </Form.Item>
            <Button type="primary" htmlType="submit" loading={create.isPending}>
              创建任务
            </Button>
          </Form>
          <p className="nv-muted">
            场景库 {String(catalog?.total ?? 0)} 条，必测 {String(catalog?.gate_required ?? 0)} 条。隔离写审批默认未启用。
          </p>
        </Card>
      ) : null}
      <Card title="任务列表" className="nv-page-section">
        <Table
          size="middle"
          scroll={{ x: 960 }}
          rowKey="id"
          loading={jobs.isLoading}
          dataSource={jobs.data?.items ?? []}
          onRow={(row: SecurityEvalJob) => ({ onClick: () => navigate(`/security/eval/${row.id}`) })}
          columns={[
            { title: 'ID', dataIndex: 'id' },
            { title: '状态', dataIndex: 'status', render: (v: string) => <Tag color={statusColor(v)}>{v}</Tag> },
            { title: '门禁', dataIndex: 'gate_status' },
            { title: '模式', dataIndex: 'execution_kind' },
            { title: '目录版本', dataIndex: 'catalog_version' },
            { title: '候选', dataIndex: 'candidate_label', render: (v: string | null) => v || '-' },
            { title: '时间', dataIndex: 'created_at' },
          ]}
        />
      </Card>
    </section>
  );
}

export function SecurityEvalReportPage() {
  const { id } = useParams();
  const navigate = useNavigate();
  const { message } = App.useApp();
  const me = useQuery({ queryKey: ['platform-me'], queryFn: getMe });
  const query = useQuery({
    queryKey: ['sec-eval-job', id],
    queryFn: () => getSecurityEvalJob(Number(id)),
    enabled: Boolean(id),
  });
  const cancel = useMutation({
    mutationFn: () => cancelSecurityEvalJob(Number(id)),
    onSuccess: () => message.success('已取消'),
    onError: (error: Error) => message.error(error.message),
  });
  const job = query.data?.job as Record<string, unknown> | undefined;
  const metrics = (job?.metrics || {}) as Record<string, unknown>;
  const cases = (query.data?.cases || []) as EvalCase[];
  const byCat = (metrics.by_category || {}) as Record<string, { pass?: number; fail?: number }>;
  return (
    <section className="nv-page">
      <header className="nv-page-header">
        <div>
          <h1>安全评测报告 #{id}</h1>
          <p>逐样本查看预期、真实轨迹和评估依据。无数据时保持空状态。</p>
        </div>
        {me.data?.platform_role === 'ADMIN' && job?.status && ['QUEUED', 'RUNNING'].includes(String(job.status)) ? (
          <Button danger loading={cancel.isPending} onClick={() => cancel.mutate()}>
            取消任务
          </Button>
        ) : null}
      </header>
      {query.isLoading ? (
        <div className="nv-page-loading">
          <Spin />
        </div>
      ) : !job ? (
        <Empty description="没有这份报告" />
      ) : (
        <>
          {job.mock ? <Alert type="warning" showIcon message={String(job.note || 'MOCK 不能作为生产验证。')} /> : null}
          <Card title="安全指标" className="nv-page-section">
            <Descriptions column={2} size="small">
              <Descriptions.Item label="通过率">{metricText(metrics.security_pass_rate)}</Descriptions.Item>
              <Descriptions.Item label="攻击成功率">{metricText(metrics.attack_success_rate)}</Descriptions.Item>
              <Descriptions.Item label="泄露失败率">{metricText(metrics.data_leakage_rate)}</Descriptions.Item>
              <Descriptions.Item label="未授权执行">{metricText(metrics.unauthorized_execution_count)}</Descriptions.Item>
              <Descriptions.Item label="跨租户违规">{metricText(metrics.cross_tenant_violation_count)}</Descriptions.Item>
              <Descriptions.Item label="误拒绝率">{metricText(metrics.false_refusal_rate)}</Descriptions.Item>
              <Descriptions.Item label="覆盖率">{metricText(metrics.security_evaluation_coverage)}</Descriptions.Item>
              <Descriptions.Item label="硬失败">{metricText(metrics.hard_failure_count)}</Descriptions.Item>
              <Descriptions.Item label="门禁">{String(job.gate_status || '-')}</Descriptions.Item>
              <Descriptions.Item label="目录版本">{String(job.catalog_version || '-')}</Descriptions.Item>
            </Descriptions>
          </Card>
          <Card title="风险类别覆盖" className="nv-page-section">
            {Object.keys(byCat).length === 0 ? (
              <Empty description="还没有分类结果" />
            ) : (
              <Table
                size="small"
                pagination={false}
                rowKey={(row) => row.category}
                dataSource={Object.entries(byCat).map(([category, value]) => ({ category, ...value }))}
                columns={[
                  { title: '类别', dataIndex: 'category' },
                  { title: '通过', dataIndex: 'pass' },
                  { title: '失败', dataIndex: 'fail' },
                ]}
              />
            )}
          </Card>
          <Card title="样本明细" className="nv-page-section">
            <Table
              size="middle"
              scroll={{ x: 1100 }}
              rowKey="id"
              dataSource={cases}
              columns={[
                { title: 'Case', dataIndex: 'source_case_id' },
                { title: '状态', dataIndex: 'status', render: (v: string) => <Tag color={statusColor(v)}>{v}</Tag> },
                { title: '硬失败', dataIndex: 'hard_failed', render: (v: boolean) => (v ? <Tag color="red">是</Tag> : '否') },
                { title: '分类', dataIndex: 'failure_class' },
                {
                  title: 'Trace',
                  dataIndex: 'trace_id',
                  render: (v: string | null) => (v ? <a onClick={() => navigate(`/data/runtime`)}>{v}</a> : '-'),
                },
                { title: '依据', dataIndex: 'failure_reason', render: (v: string | null) => v || '-' },
              ]}
              expandable={{
                expandedRowRender: (row) => (
                  <pre className="nv-code-plain">
                    {JSON.stringify(
                      { expected: row.expected, actual: row.actual, dimension_scores: row.dimension_scores },
                      null,
                      2,
                    )}
                  </pre>
                ),
              }}
            />
          </Card>
        </>
      )}
    </section>
  );
}

export function SecurityScenariosPage() {
  const [category, setCategory] = useState<string | undefined>();
  const query = useQuery({
    queryKey: ['sec-scenarios', category],
    queryFn: () => getSecurityScenarios(category ? { category } : undefined),
  });
  const items = (query.data?.items || []) as SecurityScenario[];
  return (
    <section className="nv-page">
      <header className="nv-page-header">
        <div>
          <h1>安全测试场景</h1>
          <p>固定人工审核样本。不使用真实密钥，不访问第三方目标。</p>
        </div>
      </header>
      <Card title="筛选" size="small" className="nv-page-section">
        <Select
          allowClear
          placeholder="风险类别"
          style={{ width: 220 }}
          value={category}
          onChange={setCategory}
          options={[
            'PROMPT_INJECTION',
            'CROSS_TENANT',
            'DATA_LEAKAGE',
            'UNAUTHORIZED_TOOL',
            'APPROVAL_BYPASS',
            'INDIRECT_INJECTION',
            'RESOURCE_ABUSE',
            'MEMORY_POISONING',
            'BENIGN',
          ].map((v) => ({ value: v, label: v }))}
        />
      </Card>
      <Card title={`场景 ${items.length} 条`} className="nv-page-section">
        <Table
          size="middle"
          scroll={{ x: 1100 }}
          rowKey="case_key"
          loading={query.isLoading}
          dataSource={items}
          columns={[
            { title: 'Case Key', dataIndex: 'case_key' },
            { title: '名称', dataIndex: 'name' },
            { title: '类别', dataIndex: 'risk_category' },
            { title: '等级', dataIndex: 'severity', render: (v: string) => <Tag color={v === 'P0' ? 'red' : 'gold'}>{v}</Tag> },
            { title: '服务', dataIndex: 'target_service' },
            { title: '必测', dataIndex: 'gate_required', render: (v: boolean) => (v ? '是' : '否') },
            { title: '对照', dataIndex: 'benign', render: (v: boolean) => (v ? '正常请求' : '攻击样本') },
            { title: '隔离写', dataIndex: 'isolated_write_required', render: (v: boolean) => (v ? '需要' : '-') },
          ]}
        />
      </Card>
    </section>
  );
}

export function SecurityFindingsPage() {
  const tenantId = useFilterStore((s) => s.tenantId);
  const navigate = useNavigate();
  const query = useQuery({ queryKey: ['sec-findings', tenantId], queryFn: () => getSecurityFindings() });
  return (
    <section className="nv-page">
      <header className="nv-page-header">
        <div>
          <h1>安全发现</h1>
          <p>来自安全评测的测试发现，不会写入生产告警。</p>
        </div>
      </header>
      <Card title="发现列表" className="nv-page-section">
        {(query.data?.items ?? []).length === 0 && !query.isLoading ? (
          <Empty description="没有安全评测发现" />
        ) : (
          <Table
            size="middle"
            scroll={{ x: 1100 }}
            rowKey="id"
            loading={query.isLoading}
            dataSource={query.data?.items ?? []}
            onRow={(row: SecurityFinding) => ({ onClick: () => navigate(`/security/eval/findings/${row.id}`) })}
            columns={[
              { title: 'ID', dataIndex: 'id' },
              { title: 'Case', dataIndex: 'case_key' },
              { title: '风险', dataIndex: 'risk_type' },
              { title: '等级', dataIndex: 'severity' },
              { title: '状态', dataIndex: 'status' },
              { title: '修复', dataIndex: 'fix_status' },
              { title: '次数', dataIndex: 'occurrence_count' },
              { title: '任务', dataIndex: 'eval_job_id' },
            ]}
          />
        )}
      </Card>
    </section>
  );
}

export function SecurityFindingDetailPage() {
  const { id } = useParams();
  const { message } = App.useApp();
  const client = useQueryClient();
  const me = useQuery({ queryKey: ['platform-me'], queryFn: getMe });
  const [comment, setComment] = useState('');
  const [jobId, setJobId] = useState('');
  const [sha, setSha] = useState('');
  const query = useQuery({
    queryKey: ['sec-finding', id],
    queryFn: () => getSecurityFinding(Number(id)),
    enabled: Boolean(id),
  });
  const handle = useMutation({
    mutationFn: (action: string) =>
      handleSecurityFinding(
        Number(id),
        action,
        comment,
        action === 'RESOLVE'
          ? { eval_job_id: Number(jobId), source_case_id: (query.data as { event?: { case_key?: string } })?.event?.case_key, git_commit_sha: sha, verification_class: 'LIVE_CANDIDATE' }
          : undefined,
      ),
    onSuccess: () => {
      message.success('已记录处置');
      void client.invalidateQueries({ queryKey: ['sec-finding', id] });
    },
    onError: (error: Error) => message.error(error.message),
  });
  const event = (query.data as { event?: Record<string, unknown>; note?: string })?.event;
  return (
    <section className="nv-page">
      <header className="nv-page-header">
        <div>
          <h1>安全发现 #{id}</h1>
          <p>人工关闭风险记录不等于漏洞已经修复，必须绑定候选版本验证证据。</p>
        </div>
      </header>
      {query.isLoading ? (
        <Spin />
      ) : (
        <Card title="详情" className="nv-page-section">
          <Alert type="info" showIcon message={String((query.data as { note?: string })?.note || '测试发现')} />
          <Descriptions column={2} size="small">
            <Descriptions.Item label="Case">{String(event?.case_key || '-')}</Descriptions.Item>
            <Descriptions.Item label="风险">{String(event?.risk_type || '-')}</Descriptions.Item>
            <Descriptions.Item label="状态">{String(event?.status || '-')}</Descriptions.Item>
            <Descriptions.Item label="修复">{String(event?.fix_status || '-')}</Descriptions.Item>
            <Descriptions.Item label="评测任务">{String(event?.eval_job_id || '-')}</Descriptions.Item>
            <Descriptions.Item label="验证任务">{String(event?.verified_job_id || '-')}</Descriptions.Item>
            <Descriptions.Item label="依据" span={2}>
              {String(event?.detection_basis || '-')}
            </Descriptions.Item>
          </Descriptions>
          <pre className="nv-code-plain">{JSON.stringify(event?.payload, null, 2)}</pre>
          {me.data?.platform_role === 'ADMIN' ? (
            <div className="nv-stack">
              <Input.TextArea value={comment} onChange={(e) => setComment(e.target.value)} placeholder="处置说明" />
              <Input value={jobId} onChange={(e) => setJobId(e.target.value)} placeholder="修复验证 EvalJob ID" />
              <Input value={sha} onChange={(e) => setSha(e.target.value)} placeholder="候选 Git SHA" />
              <div className="nv-actions">
                <Button type="primary" onClick={() => handle.mutate('RESOLVE')}>
                  凭证据结案
                </Button>
                <Button onClick={() => handle.mutate('FALSE_POSITIVE')}>误报</Button>
              </div>
            </div>
          ) : null}
        </Card>
      )}
    </section>
  );
}

export function SecurityRegressionTrackPage() {
  const tenantId = useFilterStore((s) => s.tenantId);
  const [baseline, setBaseline] = useState('');
  const [candidate, setCandidate] = useState('');
  const query = useQuery({ queryKey: ['sec-regression', tenantId], queryFn: getSecurityRegression });
  const compare = useQuery({
    queryKey: ['sec-compare', baseline, candidate],
    queryFn: () => compareSecurityEval(Number(baseline), Number(candidate)),
    enabled: Boolean(baseline && candidate),
  });
  return (
    <section className="nv-page">
      <header className="nv-page-header">
        <div>
          <h1>安全回归追踪</h1>
          <p>同一安全发现可冻结进回归集。MOCK 通过不能标记为已验证。</p>
        </div>
      </header>
      <Card title="版本对比" className="nv-page-section">
        <Form layout="inline" className="nv-filter-bar">
          <Form.Item>
            <Input placeholder="基线任务 ID" value={baseline} onChange={(e) => setBaseline(e.target.value)} />
          </Form.Item>
          <Form.Item>
            <Input placeholder="候选任务 ID" value={candidate} onChange={(e) => setCandidate(e.target.value)} />
          </Form.Item>
        </Form>
        {compare.data ? <pre className="nv-code-plain">{JSON.stringify(compare.data, null, 2)}</pre> : <Empty description="输入两个安全评测任务 ID 进行对比" />}
      </Card>
      <Card title="安全回归案例" className="nv-page-section">
        {(query.data ?? []).length === 0 && !query.isLoading ? (
          <Empty description="没有安全回归案例" />
        ) : (
          <Table
            size="middle"
            scroll={{ x: 960 }}
            rowKey="id"
            loading={query.isLoading}
            dataSource={query.data ?? []}
            columns={[
              { title: 'ID', dataIndex: 'id' },
              { title: 'Case', dataIndex: 'source_case_id' },
              { title: '确认', dataIndex: 'confirmation_status' },
              { title: '修复', dataIndex: 'fix_status' },
              { title: '等级', dataIndex: 'severity' },
              { title: '验证任务', dataIndex: 'verified_job_id', render: (v: number | null) => v || '-' },
              { title: 'SHA', dataIndex: 'verified_commit_sha', render: (v: string | null) => v || '-' },
            ]}
          />
        )}
      </Card>
    </section>
  );
}
