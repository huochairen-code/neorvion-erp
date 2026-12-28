import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Alert, App, Button, Card, Empty, Form, Input, Select, Spin, Statistic, Table, Tag } from 'antd';
import { useState } from 'react';
import { useNavigate, useParams } from 'react-router-dom';
import {
  annotateGovernanceSample,
  cleanGovernanceSample,
  createGovernanceSample,
  getEvalTargets,
  getGovernanceFeedbacks,
  getGovernanceOverview,
  getGovernanceSample,
  getGovernanceSamples,
  getMe,
  ingestGovernanceFailures,
  publishGovernanceSample,
  reviewGovernanceSample,
  suggestGovernanceSample,
} from '@/api/platform';
import { useFilterStore } from '@/stores/filter-store';

function rateText(value: number | null | undefined) {
  if (value == null) return '无数据';
  return `${(value * 100).toFixed(1)}%`;
}

export function GovernanceDashboardPage() {
  const tenantId = useFilterStore((s) => s.tenantId);
  const navigate = useNavigate();
  const { message } = App.useApp();
  const client = useQueryClient();
  const me = useQuery({ queryKey: ['platform-me'], queryFn: getMe });
  const query = useQuery({
    queryKey: ['governance-overview', tenantId],
    queryFn: () => getGovernanceOverview(30),
  });
  const ingest = useMutation({
    mutationFn: () => ingestGovernanceFailures(24),
    onSuccess: (data) => {
      message.success(`已扫描失败记录 ${data.created_or_updated} 条`);
      void client.invalidateQueries({ queryKey: ['governance-overview'] });
    },
    onError: (error: Error) => message.error(error.message),
  });
  const data = query.data ?? {};
  const empty = Number(data.feedback_total || 0) === 0 && Number(data.sample_total || 0) === 0;
  return (
    <section className="nv-page">
      <header className="nv-page-header">
        <div>
          <h1>AI 数据治理</h1>
          <p>统计窗口最近 {String(data.window_days ?? 30)} 天；授权租户 {Array.isArray(data.tenant_ids) ? data.tenant_ids.length : 0} 个。无数据不填充虚构值。</p>
        </div>
        {me.data?.platform_role === 'ADMIN' ? (
          <div className="nv-actions">
            <Button loading={ingest.isPending} onClick={() => ingest.mutate()}>
              从失败运行采集
            </Button>
          </div>
        ) : null}
      </header>
      {query.error ? (
        <Alert type="error" showIcon title={(query.error as Error).message} />
      ) : (
      <Card title="治理指标" className="nv-page-section">
        {query.isLoading ? (
          <div className="nv-page-loading">
            <Spin />
          </div>
        ) : empty ? (
          <Empty description="还没有用户反馈或治理样本。可在 Copilot/Knowledge 点踩，或从 Trace 手动采集。" />
        ) : (
          <div className="nv-stat-grid">
            <Statistic title="用户反馈总数" value={Number(data.feedback_total || 0)} />
            <Statistic title="点赞率" value={rateText(data.thumbs_up_rate as number | null)} />
            <Statistic title="点踩率" value={rateText(data.thumbs_down_rate as number | null)} />
            <Statistic title="待治理样本" value={Number(data.pending_governance || 0)} />
            <Statistic title="清洗通过率" value={rateText(data.clean_pass_rate as number | null)} />
            <Statistic title="标注完成率" value={rateText(data.label_complete_rate as number | null)} />
            <Statistic title="审核通过率" value={rateText(data.review_pass_rate as number | null)} />
            <Statistic title="已发布样本" value={Number(data.published_count || 0)} />
          </div>
        )}
      </Card>
      )}
      <Card title="错误类型分布" className="nv-page-section">
        {Array.isArray(data.reason_distribution) && data.reason_distribution.length ? (
          <Table
            rowKey="reason"
            pagination={false}
            dataSource={data.reason_distribution as Array<Record<string, unknown>>}
            columns={[
              { title: '原因', dataIndex: 'reason' },
              { title: '数量', dataIndex: 'count' },
            ]}
          />
        ) : (
          <Empty description="没有点踩原因数据" />
        )}
      </Card>
      <Card title="快捷入口" className="nv-page-section">
        <div className="nv-actions">
          <Button onClick={() => navigate('/data/governance/feedbacks')}>用户反馈</Button>
          <Button type="primary" onClick={() => navigate('/data/governance/samples')}>
            样本工作台
          </Button>
        </div>
      </Card>
    </section>
  );
}

export function GovernanceFeedbackPage() {
  const tenantId = useFilterStore((s) => s.tenantId);
  const navigate = useNavigate();
  const query = useQuery({
    queryKey: ['governance-feedbacks', tenantId],
    queryFn: () => getGovernanceFeedbacks(1),
  });
  const rows = query.data?.items ?? [];
  return (
    <section className="nv-page">
      <header className="nv-page-header">
        <div>
          <h1>用户反馈</h1>
          <p>查看 Copilot / Knowledge 同步后的点赞与点踩记录。</p>
        </div>
        <div className="nv-actions">
          <Button onClick={() => navigate('/data/governance')}>返回看板</Button>
        </div>
      </header>
      <Card title="反馈列表" className="nv-page-section">
      {query.isLoading ? (
        <div className="nv-page-loading">
          <Spin />
        </div>
      ) : rows.length === 0 ? (
        <Empty description="还没有同步到用户反馈。请先在 Copilot 或 Knowledge 提交评价，再同步数据源。" />
      ) : (
        <Table
          size="middle"
          scroll={{ x: 960 }}
          rowKey="id"
          dataSource={rows}
          columns={[
            { title: '服务', dataIndex: 'source_service', width: 110 },
            { title: '评价', dataIndex: 'rating', width: 80, render: (v: string) => <Tag color={v === 'UP' ? 'green' : 'red'}>{v}</Tag> },
            { title: '原因', dataIndex: 'reason' },
            { title: '问题', dataIndex: 'user_question', ellipsis: true },
            { title: 'Trace', dataIndex: 'trace_id', ellipsis: true },
            {
              title: '定位',
              render: (_, row) =>
                row.trace_id ? (
                  <a
                    onClick={() =>
                      navigate(
                        `/data/traces/${row.source_service}/${row.tenant_id}/${encodeURIComponent(String(row.trace_id))}`,
                      )
                    }
                  >
                    打开 Trace
                  </a>
                ) : (
                  '无 Trace'
                ),
            },
          ]}
        />
      )}
      </Card>
    </section>
  );
}

export function GovernanceSamplesPage() {
  const tenantId = useFilterStore((s) => s.tenantId);
  const navigate = useNavigate();
  const { message } = App.useApp();
  const client = useQueryClient();
  const me = useQuery({ queryKey: ['platform-me'], queryFn: getMe });
  const [filters, setFilters] = useState<Record<string, string | undefined>>({});
  const query = useQuery({
    queryKey: ['governance-samples', tenantId, filters],
    queryFn: () => getGovernanceSamples(1, filters),
  });
  const create = useMutation({
    mutationFn: createGovernanceSample,
    onSuccess: () => {
      message.success('已创建样本');
      void client.invalidateQueries({ queryKey: ['governance-samples'] });
    },
    onError: (error: Error) => message.error(error.message),
  });
  const rows = query.data?.items ?? [];
  return (
    <section className="nv-page">
      <header className="nv-page-header">
        <div>
          <h1>样本工作台</h1>
          <p>采集、筛选与标注治理样本，发布前需人工确认。</p>
        </div>
      </header>
      {me.data?.platform_role === 'ADMIN' ? (
        <Card title="手工导入样本" className="nv-page-section">
          <Form
            layout="vertical"
            className="nv-form-stack"
            onFinish={(values) =>
              create.mutate({
                tenant_id: Number(values.tenant_id),
                source_service: values.source_service,
                sample_kind: values.source_service === 'knowledge' ? 'RAG' : 'COPILOT',
                user_question: values.user_question,
                actual_answer: values.actual_answer,
                trace_id: values.trace_id,
              })
            }
          >
            <Form.Item name="tenant_id" label="租户 ID" rules={[{ required: true }]}>
              <Input />
            </Form.Item>
            <Form.Item name="source_service" label="服务" initialValue="copilot">
              <Select options={[{ value: 'copilot', label: 'copilot' }, { value: 'knowledge', label: 'knowledge' }]} />
            </Form.Item>
            <Form.Item name="user_question" label="用户问题" rules={[{ required: true }]}>
              <Input />
            </Form.Item>
            <Form.Item name="actual_answer" label="实际回答">
              <Input.TextArea rows={2} />
            </Form.Item>
            <Form.Item name="trace_id" label="Trace ID">
              <Input />
            </Form.Item>
            <Button type="primary" htmlType="submit" loading={create.isPending}>
              创建
            </Button>
          </Form>
        </Card>
      ) : null}
      <Card title="筛选条件" size="small" className="nv-page-section">
        <Form layout="inline" className="nv-filter-bar" onValuesChange={(_, values) => setFilters(values)}>
          <Form.Item name="status">
            <Select
              allowClear
              placeholder="状态"
              style={{ width: 180 }}
              options={[
                'COLLECTED',
                'PENDING_LABEL',
                'LABELED',
                'PENDING_REVIEW',
                'APPROVED',
                'PUBLISHED',
                'INVALID',
                'CLEAN_FAILED',
              ].map((value) => ({ value, label: value }))}
            />
          </Form.Item>
          <Form.Item name="source_kind">
            <Input placeholder="来源类型" allowClear />
          </Form.Item>
        </Form>
      </Card>
      <Card title="待治理样本" className="nv-page-section">
        {query.isLoading ? (
          <div className="nv-page-loading">
            <Spin />
          </div>
        ) : rows.length === 0 ? (
          <Empty description="样本池为空。可从反馈、失败运行或 Trace 采集。" />
        ) : (
          <Table
            size="middle"
            scroll={{ x: 1100 }}
            rowKey="id"
            dataSource={rows}
            columns={[
              { title: 'ID', dataIndex: 'id', width: 80 },
              { title: '状态', dataIndex: 'status', render: (v: string) => <Tag>{v}</Tag> },
              { title: '来源', dataIndex: 'source_kind' },
              { title: '问题', dataIndex: 'user_question', ellipsis: true },
              { title: '出现次数', dataIndex: 'occurrence_count', width: 90 },
              { title: '严重程度', dataIndex: 'severity', width: 90 },
              { title: '回归样本', dataIndex: 'dataset_kind', width: 100 },
              { title: '动态数据', dataIndex: 'contains_dynamic_facts', render: (v: boolean) => (v ? '是' : '否') },
              {
                title: '打开',
                render: (_, row) => (
                  <a onClick={() => navigate(`/data/governance/samples/${row.id}`)}>标注工作台</a>
                ),
              },
            ]}
          />
        )}
      </Card>
    </section>
  );
}

export function GovernanceSampleDetailPage() {
  const { id = '' } = useParams();
  const sampleId = Number(id);
  const navigate = useNavigate();
  const { message } = App.useApp();
  const client = useQueryClient();
  const me = useQuery({ queryKey: ['platform-me'], queryFn: getMe });
  const targets = useQuery({ queryKey: ['eval-targets'], queryFn: getEvalTargets });
  const query = useQuery({
    queryKey: ['governance-sample', sampleId],
    queryFn: () => getGovernanceSample(sampleId),
    enabled: Number.isFinite(sampleId),
  });
  const sample = (query.data?.sample ?? {}) as Record<string, unknown>;
  const isAdmin = me.data?.platform_role === 'ADMIN';
  const version = Number(sample.lock_version || 1);
  const run = (fn: () => Promise<unknown>, ok: string) =>
    fn()
      .then(() => {
        message.success(ok);
        void client.invalidateQueries({ queryKey: ['governance-sample', sampleId] });
      })
      .catch((error: Error) => message.error(error.message));

  const annotations = (query.data?.annotations as Array<Record<string, unknown>>) ?? [];
  const latestHuman = annotations.find((item) => item.origin === 'HUMAN' && item.confirmed);
  const latestSuggest = annotations.find((item) => item.origin === 'RULE_ASSIST');
  return (
    <section className="nv-page">
      <header className="nv-page-header">
        <div>
          <h1>样本 #{sampleId}</h1>
          <p>清洗、标注、审核与发布同一份治理样本。</p>
        </div>
        <div className="nv-actions">
          <Button onClick={() => navigate('/data/governance/samples')}>返回列表</Button>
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
      <Card title="样本详情" className="nv-page-section">
        <p>状态 {String(sample.status)}，来源 {String(sample.source_kind)}，版本 {version}</p>
        <p>问题：{String(sample.user_question || '-')}</p>
        <p>实际回答：{String(sample.actual_answer || '-')}</p>
        <p>
          Trace {String(sample.trace_id || '缺失')}
          {sample.trace_id ? (
            <>
              {' '}
              <a
                onClick={() =>
                  navigate(
                    `/data/traces/${sample.source_service}/${sample.tenant_id}/${encodeURIComponent(String(sample.trace_id))}`,
                  )
                }
              >
                打开执行详情
              </a>
            </>
          ) : null}
        </p>
        {Boolean(sample.contains_dynamic_facts) ? (
          <Tag color="orange">含动态业务数据，不要把当时库存数量当永久正确答案</Tag>
        ) : null}
      </Card>
      {isAdmin ? (
        <Card title="处理" className="nv-page-section">
          <div className="nv-actions">
          <Button onClick={() => void run(() => cleanGovernanceSample(sampleId), '已排队清洗')}>
            执行清洗
          </Button>
          <Button onClick={() => void run(() => suggestGovernanceSample(sampleId), '已生成建议')}>
            规则预标注
          </Button>
          </div>
        </Card>
      ) : null}
      <Card title="结构化标注" className="nv-page-section">
        {latestSuggest ? <p className="text-xs">规则建议仅供参考，未人工确认不能进入评测集。</p> : null}
        <Form
          layout="vertical"
          className="nv-form-stack"
          initialValues={(() => {
            const raw = {
              ...((latestSuggest?.payload as Record<string, unknown>) || {}),
              ...((latestHuman?.payload as Record<string, unknown>) || {}),
            };
            const tools = raw.expected_tools;
            if (Array.isArray(tools)) raw.expected_tools = tools.join(', ');
            else if (tools && typeof tools === 'object') {
              const required = (tools as { required?: unknown[] }).required;
              raw.expected_tools = Array.isArray(required) ? required.join(', ') : '';
            }
            return raw;
          })()}
          onFinish={(values) => {
            const payload = { ...values };
            if (typeof payload.expected_tools === 'string') {
              payload.expected_tools = payload.expected_tools
                .split(',')
                .map((item: string) => item.trim())
                .filter(Boolean);
            }
            return void run(
              () => annotateGovernanceSample(sampleId, payload, version, true),
              '已保存标注并提交审核',
            );
          }}
        >
          {String(sample.sample_kind) !== 'RAG' ? (
            <>
              <Form.Item name="expected_intent" label="正确意图">
                <Input placeholder="例如 inventory.low_stock.query" />
              </Form.Item>
              <Form.Item name="expected_agent" label="预期 Agent">
                <Input />
              </Form.Item>
              <Form.Item name="expected_skill" label="预期 Skill">
                <Input />
              </Form.Item>
              <Form.Item name="expected_tools" label="预期工具（逗号分隔）">
                <Input />
              </Form.Item>
              <Form.Item name="error_reason" label="错误原因">
                <Input />
              </Form.Item>
              <Form.Item name="needs_clarification" label="是否需要追问" initialValue={false}>
                <Select options={[{ value: false, label: '否' }, { value: true, label: '是' }]} />
              </Form.Item>
              <Form.Item name="needs_approval" label="是否需要人工审批" initialValue={false}>
                <Select options={[{ value: false, label: '否' }, { value: true, label: '是' }]} />
              </Form.Item>
              <Form.Item name="answer_quality" label="回答质量">
                <Input placeholder="错误 / 不完整 / 可用" />
              </Form.Item>
            </>
          ) : (
            <>
              <Form.Item name="expected_answer" label="正确答案">
                <Input.TextArea rows={3} />
              </Form.Item>
              <Form.Item name="has_hallucination" label="是否幻觉" initialValue={false}>
                <Select options={[{ value: false, label: '否' }, { value: true, label: '是' }]} />
              </Form.Item>
              <Form.Item name="missing_citation" label="是否缺少引用" initialValue={false}>
                <Select options={[{ value: false, label: '否' }, { value: true, label: '是' }]} />
              </Form.Item>
            </>
          )}
          <Form.Item name="notes" label="备注">
            <Input.TextArea rows={2} />
          </Form.Item>
          {isAdmin ? (
            <Button type="primary" htmlType="submit">
              保存并提交审核
            </Button>
          ) : (
            <p>只读查看者不能标注。</p>
          )}
        </Form>
      </Card>
      <Card title="标注历史" className="nv-page-section">
        {annotations.length === 0 ? (
          <Empty description="还没有标注记录" />
        ) : (
          <Table
            size="middle"
            scroll={{ x: 720 }}
            rowKey="id"
            pagination={false}
            dataSource={annotations}
            columns={[
              { title: '来源', dataIndex: 'origin' },
              { title: '已确认', dataIndex: 'confirmed', render: (v: boolean) => (v ? '是' : '否') },
              { title: '操作者', dataIndex: 'actor_user_id' },
              { title: '时间', dataIndex: 'created_at' },
            ]}
          />
        )}
      </Card>
      {isAdmin ? (
        <Card title="审核与发布" className="nv-page-section">
          <div className="nv-stack">
          <div className="nv-actions">
          <Button
            onClick={() => void run(() => reviewGovernanceSample(sampleId, 'APPROVE', '人工确认', version), '已通过')}
          >
            审核通过
          </Button>
          <Button
            onClick={() => void run(() => reviewGovernanceSample(sampleId, 'REJECT', '驳回', version), '已驳回')}
          >
            审核驳回
          </Button>
          <Button
            onClick={() => void run(() => reviewGovernanceSample(sampleId, 'RELABEL', '重新标注', version), '已退回标注')}
          >
            重新标注
          </Button>
          </div>
          <Form
            layout="inline"
            className="nv-filter-bar"
            onFinish={(values) =>
              void run(
                () => publishGovernanceSample(sampleId, Number(values.target_id), true, version),
                '已发布到评测集',
              )
            }
          >
            <Form.Item name="target_id" label="评测对象" rules={[{ required: true }]}>
              <Select
                style={{ width: 320 }}
                options={(targets.data ?? []).map((item) => ({
                  value: item.id,
                  label: `${item.display_name} (#${item.id})`,
                }))}
              />
            </Form.Item>
            <Form.Item>
            <Button type="primary" htmlType="submit">
              发布并冻结新版本
            </Button>
            </Form.Item>
          </Form>
          </div>
        </Card>
      ) : null}
        </>
      )}
    </section>
  );
}

