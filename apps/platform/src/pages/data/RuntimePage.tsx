import { useMutation, useQuery } from '@tanstack/react-query';
import {
  Alert,
  App,
  Button,
  Card,
  Empty,
  Form,
  Input,
  Select,
  Spin,
  Switch,
  Table,
  Tag,
} from 'antd';
import { useState } from 'react';
import { useNavigate, useParams } from 'react-router-dom';
import {
  collectGovernanceFromTrace,
  getMe,
  getTrace,
  getTraces,
  type TraceRow,
} from '@/api/platform';
import { useFilterStore } from '@/stores/filter-store';

export function RuntimePage() {
  const tenantId = useFilterStore((s) => s.tenantId);
  const navigate = useNavigate();
  const [filters, setFilters] = useState<Record<string, string | number | boolean | undefined>>({
    page: 1,
  });
  const query = useQuery({
    queryKey: ['traces', tenantId, filters],
    queryFn: () =>
      getTraces(Number(filters.page || 1), {
        source_service: filters.source_service as string | undefined,
        status: filters.status as string | undefined,
        trace_id: filters.trace_id as string | undefined,
        run_id: filters.run_id as string | undefined,
        request_type: filters.request_type as string | undefined,
        has_error: filters.has_error ? true : undefined,
        min_duration_ms: filters.min_duration_ms as number | undefined,
      }),
  });
  const rows = query.data?.items ?? [];
  return (
    <section className="nv-page">
      <header className="nv-page-header">
        <div>
          <h1>AI 运行记录</h1>
          <p>查询跨服务 Trace、执行状态与耗时。</p>
        </div>
      </header>
      <Card title="筛选条件" size="small" className="nv-page-section">
        <Form
          layout="inline"
          className="nv-filter-bar"
          onValuesChange={(_, values) => setFilters({ ...filters, ...values, page: 1 })}
        >
          <Form.Item name="source_service">
            <Select
              allowClear
              placeholder="服务"
              style={{ width: 140 }}
              options={[
                { value: 'copilot', label: 'copilot' },
                { value: 'knowledge', label: 'knowledge' },
                { value: 'erp', label: 'erp' },
              ]}
            />
          </Form.Item>
          <Form.Item name="request_type">
            <Select
              allowClear
              placeholder="请求类型"
              style={{ width: 140 }}
              options={[
                { value: 'CHAT', label: '线上 Chat' },
                { value: 'RAG', label: '知识问答' },
                { value: 'EVAL', label: '评测' },
                { value: 'DOC_PROCESS', label: '文档处理' },
              ]}
            />
          </Form.Item>
          <Form.Item name="status">
            <Input placeholder="状态" allowClear />
          </Form.Item>
          <Form.Item name="trace_id">
            <Input placeholder="业务 Trace / OTel ID" allowClear />
          </Form.Item>
          <Form.Item name="run_id">
            <Input placeholder="Run ID" allowClear />
          </Form.Item>
          <Form.Item name="min_duration_ms">
            <Input placeholder="慢请求阈值(ms)" allowClear />
          </Form.Item>
          <Form.Item name="has_error" valuePropName="checked">
            <Switch checkedChildren="仅异常" unCheckedChildren="全部" />
          </Form.Item>
        </Form>
      </Card>
      <Card
        title="运行列表"
        extra={
          <span style={{ color: 'var(--nv-text-secondary)' }}>{query.data?.total ?? 0} 条记录</span>
        }
        className="nv-page-section"
      >
        {query.error ? (
          <Alert type="error" showIcon title={query.error.message} />
        ) : query.isLoading ? (
          <div className="platform-runtime-loading">
            <Spin />
          </div>
        ) : rows.length === 0 ? (
          <Empty description="还没有重建后的执行视图。请先同步 Copilot 或 Knowledge。" />
        ) : (
          <Table
            className="platform-runtime-table"
            size="middle"
            scroll={{ x: 1100 }}
            rowKey={(row) => `${row.source_service}-${row.tenant_id}-${row.trace_id}`}
            dataSource={rows}
            pagination={{
              total: query.data?.total,
              pageSize: query.data?.page_size,
              current: Number(filters.page || 1),
              onChange: (page) => setFilters({ ...filters, page }),
            }}
            columns={[
              { title: '服务', dataIndex: 'source_service', width: 110 },
              {
                title: '类型',
                dataIndex: 'request_type',
                width: 110,
                render: (v: string | null) => v || '-',
              },
              {
                title: '业务 Trace',
                dataIndex: 'trace_id',
                ellipsis: true,
                render: (v: string) => <span className="font-mono text-xs">{v}</span>,
              },
              {
                title: 'OTel',
                dataIndex: 'otel_trace_id',
                ellipsis: true,
                render: (v: string | null) =>
                  v ? <span className="font-mono text-xs">{v}</span> : '未采集',
              },
              {
                title: 'Run',
                dataIndex: 'run_id',
                width: 90,
                render: (v: string | null) => v || '-',
              },
              { title: '视图', dataIndex: 'view_kind', render: (v: string) => <Tag>{v}</Tag> },
              { title: '状态', dataIndex: 'status', width: 120 },
              {
                title: '耗时(ms)',
                dataIndex: 'duration_ms',
                render: (v: number | null) => v ?? '无数据',
              },
              {
                title: '开始时间',
                dataIndex: 'started_at',
                ellipsis: true,
                render: (v: string | null) => v || '-',
              },
              {
                title: '详情',
                render: (_, row: TraceRow) => (
                  <a
                    onClick={() =>
                      navigate(
                        `/data/traces/${row.source_service}/${row.tenant_id}/${encodeURIComponent(row.trace_id)}`,
                      )
                    }
                  >
                    查看调用链
                  </a>
                ),
              },
            ]}
          />
        )}
      </Card>
    </section>
  );
}

function Waterfall({ spans }: { spans: Array<Record<string, unknown>> }) {
  if (spans.length === 0) return <Empty description="没有可展示的 Span" />;
  const starts = spans.map((item) => Date.parse(String(item.start_time || '')) || 0);
  const minStart = Math.min(...starts.filter((item) => item > 0), 0);
  const maxDuration = Math.max(
    1,
    ...spans.map((item) => {
      const start = Date.parse(String(item.start_time || '')) || minStart;
      return start - minStart + Number(item.duration_ms || 0);
    }),
  );
  return (
    <Table
      size="middle"
      scroll={{ x: 960 }}
      rowKey={(row) => String(row.span_id)}
      dataSource={spans}
      pagination={false}
      expandable={{
        expandedRowRender: (row) => (
          <pre className="nv-code-plain">
            {JSON.stringify(row.attributes || {}, null, 2)}
          </pre>
        ),
      }}
      columns={[
        { title: '服务', dataIndex: 'service_name', width: 110, render: (v: string) => v || '-' },
        { title: '操作', dataIndex: 'operation_name' },
        { title: '状态', dataIndex: 'status', width: 100 },
        { title: '开始', dataIndex: 'start_time', ellipsis: true },
        {
          title: '耗时(ms)',
          dataIndex: 'duration_ms',
          width: 100,
          render: (v: number | null) => v ?? '无数据',
        },
        { title: '模型/工具', render: (_, row) => String(row.model_name || row.tool_name || '-') },
        {
          title: '瀑布',
          width: 220,
          render: (_, row) => {
            const start = Date.parse(String(row.start_time || '')) || minStart;
            const offset = maxDuration ? ((start - minStart) / maxDuration) * 100 : 0;
            const width = maxDuration
              ? Math.max(4, (Number(row.duration_ms || 0) / maxDuration) * 100)
              : 4;
            return (
              <div className="relative h-3 bg-[color:var(--nv-border)]">
                <div
                  className="absolute h-3 bg-blue-500"
                  style={{ left: `${Math.max(0, offset)}%`, width: `${Math.min(100, width)}%` }}
                />
              </div>
            );
          },
        },
      ]}
    />
  );
}

export function TraceDetailPage() {
  const navigate = useNavigate();
  const { message } = App.useApp();
  const tenantId = useFilterStore((s) => s.tenantId);
  const me = useQuery({ queryKey: ['platform-me'], queryFn: getMe });
  const { source = '', tenantId: tenantParam, traceId = '' } = useParams();
  const tenant = Number(tenantParam);
  const query = useQuery({
    queryKey: ['trace', source, tenant, traceId, tenantId],
    queryFn: () => getTrace(source, tenant, traceId),
  });
  const collect = useMutation({
    mutationFn: () =>
      collectGovernanceFromTrace({
        source_service: source,
        tenant_id: tenant,
        trace_id: decodeURIComponent(traceId),
      }),
    onSuccess: (row) => {
      message.success('已加入待治理样本');
      navigate(`/data/governance/samples/${row.id}`);
    },
    onError: (error: Error) => message.error(error.message),
  });
  const data = query.data ?? {};
  const trace = (data.trace as Record<string, unknown> | undefined) ?? {};
  const spans = (data.spans as Array<Record<string, unknown>>) ?? [];
  const collected = (data.collected_spans as Array<Record<string, unknown>>) ?? [];
  const security = (data.related_security_events as Array<Record<string, unknown>>) ?? [];
  return (
    <section className="nv-page">
      <header className="nv-page-header">
        <div>
          <h1>Trace 执行详情</h1>
          <p>查看业务重建调用链、OpenTelemetry Span 与关联安全事件。</p>
        </div>
        <div className="nv-actions">
            {me.data?.platform_role === 'ADMIN' ? (
              <Button loading={collect.isPending} onClick={() => collect.mutate()}>
                加入治理样本
              </Button>
            ) : null}
            <Button onClick={() => navigate('/data/runtime')}>返回运行记录</Button>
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
      <Card title="执行摘要" className="nv-page-section">
        <p>{String(data.note ?? '')}</p>
        <p>
          业务 Trace {String(trace.trace_id ?? '-')}，OTel {String(trace.otel_trace_id ?? '未采集')}
          ，Run {String(trace.run_id ?? '-')}
        </p>
        <p>
          状态 {String(trace.status ?? '-')}，类型 {String(trace.request_type ?? '-')}，耗时{' '}
          {String(trace.duration_ms ?? '无数据')} ms，视图{' '}
          {String(data.view_kind ?? trace.view_kind ?? '-')}
        </p>
      </Card>
      <Card title="业务重建调用链" className="nv-page-section">{<Waterfall spans={spans} />}</Card>
      <Card title="OpenTelemetry 采集调用链" className="nv-page-section">
        {collected.length === 0 ? (
          <Empty description="没有采集到的 OTel Span。Collector/Jaeger 未启用，或该请求未被采样。" />
        ) : (
          <Waterfall
            spans={collected.map((item) => ({
              ...item,
              start_time: item.start_time_unix_ms
                ? new Date(Number(item.start_time_unix_ms)).toISOString()
                : item.start_time,
            }))}
          />
        )}
      </Card>
      {security.length > 0 ? (
        <Card title="关联安全事件" className="nv-page-section">
          <Table
            size="middle"
            scroll={{ x: 640 }}
            rowKey="id"
            dataSource={security}
            pagination={false}
            columns={[
              { title: 'ID', dataIndex: 'id' },
              { title: '类型', dataIndex: 'risk_type' },
              { title: '状态', dataIndex: 'status' },
              {
                title: '打开',
                render: (_, row) => (
                  <a onClick={() => navigate(`/security/events/${row.id}`)}>风控详情</a>
                ),
              },
            ]}
          />
        </Card>
      ) : null}
        </>
      )}
    </section>
  );
}
