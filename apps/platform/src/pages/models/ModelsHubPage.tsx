import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Alert, App, Button, Card, Empty, Form, Input, InputNumber, Select, Space, Spin, Switch, Table, Tag } from 'antd';
import { useNavigate } from 'react-router-dom';
import {
  addModelPricing,
  enableModel,
  getMe,
  getModelBudgetEvents,
  getModelBudgets,
  getModelCalls,
  getModelCost,
  getModelRoutes,
  getModels,
  testModel,
  upsertModel,
  upsertModelBudget,
  upsertModelRoute,
  type BudgetRow,
  type ModelCallRow,
  type ModelRow,
  type RouteRow,
} from '@/api/platform';
import { useFilterStore } from '@/stores/filter-store';

function healthColor(state?: string) {
  if (state === 'VERIFIED' || state === 'HEALTHY') return 'green';
  if (state === 'UNHEALTHY') return 'red';
  if (state === 'CONFIGURED') return 'gold';
  return 'default';
}

export function ModelsPage() {
  const { message } = App.useApp();
  const client = useQueryClient();
  const me = useQuery({ queryKey: ['platform-me'], queryFn: getMe });
  const query = useQuery({ queryKey: ['models'], queryFn: getModels });
  const admin = me.data?.platform_role === 'ADMIN';
  const enable = useMutation({
    mutationFn: ({ key, enabled }: { key: string; enabled: boolean }) => enableModel(key, enabled),
    onSuccess: () => client.invalidateQueries({ queryKey: ['models'] }),
    onError: (error: Error) => message.error(error.message),
  });
  const save = useMutation({
    mutationFn: upsertModel,
    onSuccess: () => {
      message.success('已保存模型注册');
      client.invalidateQueries({ queryKey: ['models'] });
    },
    onError: (error: Error) => message.error(error.message),
  });
  const price = useMutation({
    mutationFn: addModelPricing,
    onSuccess: () => message.success('已新增价格版本，历史费用不会被改写'),
    onError: (error: Error) => message.error(error.message),
  });
  const probe = useMutation({
    mutationFn: testModel,
    onSuccess: (data) => {
      const checks = (data.checks as Record<string, boolean>) || {};
      const parts = [
        checks.configured ? '已配置' : '配置不完整',
        checks.has_pricing ? '有价格版本' : '无价格',
        checks.verified_by_real_call ? '已有真实调用' : '尚未真实调用',
      ];
      message.info(`${String(data.model_key)}：${parts.join('；')}。${String(data.note || '')}`);
      client.invalidateQueries({ queryKey: ['models'] });
    },
    onError: (error: Error) => message.error(error.message),
  });
  return (
    <section className="nv-page">
      <header className="nv-page-header">
        <div>
          <h1>模型管理</h1>
          <p>注册不等于可用。健康检查和真实调用通过后才能视为治理内模型。</p>
        </div>
      </header>
      <Alert
        type="info"
        showIcon
        message="不在此保存 API Key。密钥继续使用源服务环境变量引用。价格变更只产生新版本。"
      />
      {admin ? (
        <Card title="注册 / 更新模型" className="nv-page-section">
          <Form
            layout="inline"
            className="nv-filter-bar"
            onFinish={(values) => save.mutate(values)}
            initialValues={{ model_type: 'CHAT', provider_key: 'openai_compat' }}
          >
            <Form.Item name="model_key" rules={[{ required: true }]}>
              <Input placeholder="model_key" />
            </Form.Item>
            <Form.Item name="provider_model_id">
              <Input placeholder="供应商模型 ID" />
            </Form.Item>
            <Form.Item name="model_type">
              <Select
                style={{ width: 140 }}
                options={['CHAT', 'EMBEDDING', 'RERANK', 'IMAGE'].map((v) => ({ value: v, label: v }))}
              />
            </Form.Item>
            <Form.Item name="provider_key">
              <Input placeholder="provider_key" />
            </Form.Item>
            <Button type="primary" htmlType="submit" loading={save.isPending}>
              保存
            </Button>
          </Form>
          <Form layout="inline" className="nv-filter-bar" style={{ marginTop: 12 }} onFinish={(values) => price.mutate(values)}>
            <Form.Item name="model_key" rules={[{ required: true }]}>
              <Input placeholder="model_key" />
            </Form.Item>
            <Form.Item name="pricing_version" rules={[{ required: true }]}>
              <Input placeholder="价格版本，如 2027-01" />
            </Form.Item>
            <Form.Item name="input_price">
              <InputNumber placeholder="输入单价 / 百万 token" />
            </Form.Item>
            <Form.Item name="output_price">
              <InputNumber placeholder="输出单价 / 百万 token" />
            </Form.Item>
            <Button htmlType="submit" loading={price.isPending}>
              新增价格版本
            </Button>
          </Form>
        </Card>
      ) : null}
      <Card title="已注册模型" className="nv-page-section">
        {query.error ? (
          <Alert type="error" showIcon title={(query.error as Error).message} />
        ) : query.isLoading ? (
          <div className="nv-page-loading">
            <Spin />
          </div>
        ) : (query.data ?? []).length === 0 ? (
          <Empty description="还没有注册模型。" />
        ) : (
          <Table
            size="middle"
            rowKey="id"
            scroll={{ x: 1100 }}
            dataSource={query.data}
            columns={[
              { title: 'Key', dataIndex: 'model_key' },
              { title: '供应商', dataIndex: 'provider_key', width: 140 },
              { title: '类型', dataIndex: 'model_type', width: 110 },
              {
                title: '能力',
                dataIndex: 'capabilities',
                render: (v: string[]) => (v || []).join(', ') || '-',
              },
              {
                title: '健康',
                dataIndex: 'health_state',
                render: (v: string, row: ModelRow) => (
                  <Tag color={healthColor(v)} title={row.health_detail}>
                    {v}
                  </Tag>
                ),
              },
              { title: '价格版本', dataIndex: 'pricing_version', render: (v: string | null) => v || '未配置' },
              {
                title: '启用',
                dataIndex: 'enabled',
                render: (v: boolean, row: ModelRow) => (
                  <Switch
                    checked={v}
                    disabled={!admin}
                    onChange={(enabled) => enable.mutate({ key: row.model_key, enabled })}
                  />
                ),
              },
              {
                title: '检查',
                key: 'test',
                width: 110,
                render: (_: unknown, row: ModelRow) => (
                  <Button
                    size="small"
                    disabled={!admin}
                    loading={probe.isPending}
                    onClick={() => probe.mutate(row.model_key)}
                  >
                    就绪检查
                  </Button>
                ),
              },
            ]}
          />
        )}
      </Card>
    </section>
  );
}

export function ModelRoutingPage() {
  const { message } = App.useApp();
  const client = useQueryClient();
  const me = useQuery({ queryKey: ['platform-me'], queryFn: getMe });
  const query = useQuery({ queryKey: ['model-routes'], queryFn: getModelRoutes });
  const save = useMutation({
    mutationFn: upsertModelRoute,
    onSuccess: () => {
      message.success('已保存路由策略');
      client.invalidateQueries({ queryKey: ['model-routes'] });
    },
    onError: (error: Error) => message.error(error.message),
  });
  const admin = me.data?.platform_role === 'ADMIN';
  return (
    <section className="nv-page">
      <header className="nv-page-header">
        <div>
          <h1>路由策略</h1>
          <p>确定性规则选择主模型和备用模型。Embedding 不允许切换到不兼容索引。</p>
        </div>
      </header>
      {admin ? (
        <Card title="新增 / 更新策略" className="nv-page-section">
          <Form layout="inline" className="nv-filter-bar" onFinish={(values) => save.mutate(values)}>
            <Form.Item name="alias" rules={[{ required: true }]}>
              <Input placeholder="copilot.agent.default" />
            </Form.Item>
            <Form.Item name="primary_model_key">
              <Input placeholder="主模型 key" />
            </Form.Item>
            <Form.Item name="fallback_model_keys">
              <Select mode="tags" style={{ minWidth: 180 }} placeholder="备用模型" tokenSeparators={[',']} />
            </Form.Item>
            <Form.Item name="model_type" initialValue="CHAT">
              <Select style={{ width: 140 }} options={['CHAT', 'EMBEDDING', 'RERANK', 'IMAGE'].map((v) => ({ value: v, label: v }))} />
            </Form.Item>
            <Button type="primary" htmlType="submit" loading={save.isPending}>
              保存
            </Button>
          </Form>
        </Card>
      ) : null}
      <Card title="当前策略" className="nv-page-section">
        {query.isLoading ? (
          <Spin />
        ) : (query.data ?? []).length === 0 ? (
          <Empty description="还没有路由策略。" />
        ) : (
          <Table
            size="middle"
            rowKey="id"
            dataSource={query.data}
            columns={[
              { title: '别名', dataIndex: 'alias' },
              { title: '版本', dataIndex: 'version', width: 80 },
              { title: '主模型', dataIndex: 'primary_model_key' },
              {
                title: '备用',
                dataIndex: 'fallback_model_keys',
                render: (v: string[]) => (v || []).join(', ') || '-',
              },
              { title: '允许 Fallback', dataIndex: 'allow_fallback', render: (v: boolean) => (v ? '是' : '否') },
              { title: '优先级', dataIndex: 'priority', width: 80 },
            ]}
          />
        )}
      </Card>
    </section>
  );
}

function money(item?: { amount?: string | null; currency?: string | null; availability?: string; reason?: string; unknown_count?: number; calls?: number }) {
  if (!item) return '无数据';
  if (item.availability === 'EMPTY' || item.calls === 0) return '无数据';
  if (item.availability === 'UNAVAILABLE') return item.reason || '不可汇总';
  if (item.amount == null) return `未知（调用 ${item.calls ?? 0}，未知用量 ${item.unknown_count ?? 0}）`;
  return `${item.amount} ${item.currency || ''}（调用 ${item.calls ?? 0}，未知 ${item.unknown_count ?? 0}）`;
}

export function ModelCostPage() {
  const tenantId = useFilterStore((s) => s.tenantId);
  const query = useQuery({ queryKey: ['model-cost', tenantId], queryFn: getModelCost });
  const data = query.data as Record<string, unknown> | undefined;
  const ranking = (key: string) => (Array.isArray(data?.[key]) ? (data?.[key] as Array<Record<string, unknown>>) : []);
  return (
    <section className="nv-page">
      <header className="nv-page-header">
        <div>
          <h1>成本分析</h1>
          <p>只统计网关账本，不与源服务 ModelCall 同步指标相加。无数据不生成假统计。</p>
        </div>
      </header>
      {query.error ? <Alert type="error" showIcon title={(query.error as Error).message} /> : null}
      <Card title="今日 / 本月" className="nv-page-section">
        {query.isLoading ? (
          <Spin />
        ) : (
          <Space direction="vertical">
            <div>今日：{money(data?.today as never)}</div>
            <div>本月：{money(data?.month as never)}</div>
            <div>
              Token 入/出：
              {Number((data?.today as { calls?: number } | undefined)?.calls || 0) === 0 &&
              Number((data?.month as { calls?: number } | undefined)?.calls || 0) === 0
                ? '无数据'
                : `${String((data?.tokens as { input?: number | null } | undefined)?.input ?? '未知')}/${String(
                    (data?.tokens as { output?: number | null } | undefined)?.output ?? '未知',
                  )}`}
            </div>
            <div>说明：{(data?.note as string) || '按价格表估算，不等于供应商账单。'}</div>
          </Space>
        )}
      </Card>
      <Card title="近 7 日趋势" className="nv-page-section">
        {ranking('trend').filter((row) => Number(row.calls || 0) > 0).length === 0 ? (
          <Empty description="暂无账本数据" />
        ) : (
          <Table
            size="small"
            rowKey="date"
            pagination={false}
            dataSource={ranking('trend').filter((row) => Number(row.calls || 0) > 0)}
            columns={[
              { title: '日期', dataIndex: 'date' },
              { title: '金额', render: (_: unknown, row: Record<string, unknown>) => money(row as never) },
            ]}
          />
        )}
      </Card>
      {(['by_model', 'by_tenant', 'by_service', 'by_scene'] as const).map((key) => (
        <Card key={key} title={key} className="nv-page-section">
          {ranking(key).length === 0 ? (
            <Empty description="暂无账本数据" />
          ) : (
            <Table
              size="small"
              rowKey="key"
              pagination={false}
              dataSource={ranking(key)}
              columns={[
                { title: '对象', dataIndex: 'key' },
                { title: '金额', render: (_: unknown, row: Record<string, unknown>) => money(row as never) },
              ]}
            />
          )}
        </Card>
      ))}
    </section>
  );
}

export function ModelBudgetsPage() {
  const { message } = App.useApp();
  const client = useQueryClient();
  const me = useQuery({ queryKey: ['platform-me'], queryFn: getMe });
  const query = useQuery({ queryKey: ['model-budgets'], queryFn: getModelBudgets });
  const events = useQuery({ queryKey: ['model-budget-events'], queryFn: getModelBudgetEvents });
  const save = useMutation({
    mutationFn: upsertModelBudget,
    onSuccess: () => {
      message.success('已保存预算');
      client.invalidateQueries({ queryKey: ['model-budgets'] });
    },
    onError: (error: Error) => message.error(error.message),
  });
  const admin = me.data?.platform_role === 'ADMIN';
  return (
    <section className="nv-page">
      <header className="nv-page-header">
        <div>
          <h1>预算管理</h1>
          <p>硬预算在调用前原子预占。剩余额度不是异步同步成本的倒减。</p>
        </div>
      </header>
      {admin ? (
        <Card title="配置预算" className="nv-page-section">
          <Form layout="inline" className="nv-filter-bar" onFinish={(values) => save.mutate(values)}>
            <Form.Item name="scope_type" initialValue="TENANT" rules={[{ required: true }]}>
              <Select
                style={{ width: 140 }}
                options={['PLATFORM', 'TENANT', 'USER', 'SCENE', 'EVAL'].map((v) => ({ value: v, label: v }))}
              />
            </Form.Item>
            <Form.Item name="scope_id" rules={[{ required: true }]}>
              <Input placeholder="租户 ID / * / 场景别名" />
            </Form.Item>
            <Form.Item name="amount" rules={[{ required: true }]}>
              <InputNumber placeholder="额度" min={0} />
            </Form.Item>
            <Form.Item name="period_kind" initialValue="MONTH">
              <Select style={{ width: 120 }} options={['DAY', 'MONTH'].map((v) => ({ value: v, label: v }))} />
            </Form.Item>
            <Button type="primary" htmlType="submit" loading={save.isPending}>
              保存
            </Button>
          </Form>
        </Card>
      ) : null}
      <Card title="当前周期" className="nv-page-section">
        {query.isLoading ? (
          <Spin />
        ) : (query.data ?? []).length === 0 ? (
          <Empty description="尚未配置预算。未配置硬预算的调用不能宣称已受统一硬预算保护。" />
        ) : (
          <Table
            size="middle"
            rowKey="id"
            dataSource={query.data}
            columns={[
              { title: '名称', dataIndex: 'name' },
              { title: '范围', render: (_: unknown, row: BudgetRow) => `${row.scope_type}:${row.scope_id}` },
              { title: '限额', dataIndex: 'amount' },
              { title: '预占', dataIndex: 'reserved_amount' },
              { title: '已结算', dataIndex: 'settled_amount' },
              { title: '剩余', dataIndex: 'remaining' },
              { title: '状态', dataIndex: 'status', render: (v: string) => <Tag>{v}</Tag> },
            ]}
          />
        )}
      </Card>
      <Card title="超限 / 告警" className="nv-page-section">
        {(events.data ?? []).length === 0 ? (
          <Empty description="没有预算事件。" />
        ) : (
          <Table
            size="small"
            rowKey="id"
            dataSource={events.data}
            columns={[
              { title: '类型', dataIndex: 'event_type' },
              { title: 'call_id', dataIndex: 'call_id' },
              { title: '时间', dataIndex: 'created_at' },
            ]}
          />
        )}
      </Card>
    </section>
  );
}

export function ModelCallsPage() {
  const navigate = useNavigate();
  const tenantId = useFilterStore((s) => s.tenantId);
  const query = useQuery({ queryKey: ['model-calls', tenantId], queryFn: () => getModelCalls() });
  const rows = query.data?.items ?? [];
  return (
    <section className="nv-page">
      <header className="nv-page-header">
        <div>
          <h1>模型调用记录</h1>
          <p>每次实际请求都是独立 Attempt。Fallback 会留下两条记录。</p>
        </div>
      </header>
      <Card className="nv-page-section">
        {query.isLoading ? (
          <Spin />
        ) : rows.length === 0 ? (
          <Empty description="还没有网关调用账本。" />
        ) : (
          <Table
            size="middle"
            rowKey="id"
            scroll={{ x: 1200 }}
            dataSource={rows}
            columns={[
              { title: '请求模型', dataIndex: 'requested_model' },
              { title: '实际模型', dataIndex: 'actual_model' },
              { title: '路由', dataIndex: 'routing_reason' },
              { title: 'Fallback', dataIndex: 'fallback_reason', render: (v: string | null) => v || '-' },
              { title: 'Token 入/出', render: (_: unknown, row: ModelCallRow) => `${row.input_tokens ?? '未知'}/${row.output_tokens ?? '未知'}` },
              { title: '成本', render: (_: unknown, row: ModelCallRow) => (row.estimated_cost ? `${row.estimated_cost} ${row.currency || ''}` : '未知') },
              { title: '延迟', dataIndex: 'duration_ms' },
              { title: '状态', dataIndex: 'status' },
              {
                title: 'Trace',
                dataIndex: 'trace_id',
                render: (v: string | null, row: ModelCallRow) =>
                  v ? (
                    <Button
                      type="link"
                      onClick={() =>
                        navigate(`/data/traces/${row.source_service}/${row.tenant_id || tenantId || 0}/${v}`)
                      }
                    >
                      查看
                    </Button>
                  ) : (
                    '-'
                  ),
              },
            ]}
          />
        )}
      </Card>
    </section>
  );
}
