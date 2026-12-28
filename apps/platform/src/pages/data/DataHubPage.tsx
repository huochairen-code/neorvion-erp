import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Alert, App, Button, Card, Empty, Form, Input, Spin, Table, Tag } from 'antd';
import { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import {
  getDataOverview,
  getDataSources,
  getEvents,
  getMe,
  getMetrics,
  getSyncHealth,
  getSyncJobs,
  retrySyncJob,
  syncSource,
} from '@/api/platform';
import { useFilterStore } from '@/stores/filter-store';

export function DataOverviewPage() {
  const tenantId = useFilterStore((s) => s.tenantId);
  const query = useQuery({ queryKey: ['data-overview', tenantId], queryFn: getDataOverview });
  const metrics = (query.data?.metrics ?? {}) as Record<string, Record<string, { value: number | null; availability: string; unavailable_reason?: string }>>;
  const rows = Object.entries(metrics).flatMap(([service, items]) =>
    Object.entries(items || {}).map(([key, item]) => ({
      key: `${service}.${key}`,
      service,
      metric: key,
      value: item.value,
      availability: item.availability,
      reason: item.unavailable_reason,
    })),
  );
  return (
    <section className="nv-page">
      <header className="nv-page-header">
        <div>
          <h1>数据概览</h1>
          <p>查看 Copilot、Knowledge、ERP 同步后的业务与 AI 指标。</p>
        </div>
      </header>
      <Card title="同步指标" className="nv-page-section">
        {query.error ? (
          <Alert type="error" showIcon title={(query.error as Error).message} />
        ) : query.isLoading ? (
          <div className="nv-page-loading">
            <Spin />
          </div>
        ) : rows.length === 0 ? (
        <Empty description="还没有同步数据。可手工同步，或等待 Platform 调度器按小时拉取 Copilot/Knowledge/ERP。" />
      ) : (
        <Table
          size="middle"
          scroll={{ x: 720 }}
          rowKey="key"
          dataSource={rows}
          columns={[
            { title: '服务', dataIndex: 'service' },
            { title: '指标', dataIndex: 'metric' },
            { title: '值', dataIndex: 'value', render: (v: number | null) => (v == null ? '不可用' : v) },
            {
              title: '可用性',
              dataIndex: 'availability',
              render: (v: string) => <Tag color={v === 'AVAILABLE' ? 'green' : 'orange'}>{v}</Tag>,
            },
            { title: '说明', dataIndex: 'reason' },
          ]}
        />
      )}
      </Card>
    </section>
  );
}

export function DataSourcesPage() {
  const { message } = App.useApp();
  const client = useQueryClient();
  const tenantId = useFilterStore((s) => s.tenantId);
  const me = useQuery({ queryKey: ['platform-me'], queryFn: getMe });
  const sources = useQuery({ queryKey: ['data-sources'], queryFn: getDataSources });
  const jobs = useQuery({ queryKey: ['sync-jobs'], queryFn: () => getSyncJobs() });
  const health = useQuery({ queryKey: ['sync-health', tenantId], queryFn: getSyncHealth });
  const sync = useMutation({
    mutationFn: syncSource,
    onSuccess: () => {
      message.success('已排队同步');
      void client.invalidateQueries({ queryKey: ['data-sources'] });
      void client.invalidateQueries({ queryKey: ['sync-jobs'] });
      void client.invalidateQueries({ queryKey: ['sync-health'] });
    },
    onError: (error: Error) => message.error(error.message),
  });
  return (
    <section className="nv-page">
      <header className="nv-page-header">
        <div>
          <h1>数据源与同步</h1>
          <p>管理源服务、查看同步健康状态与同步记录。</p>
        </div>
      </header>
      <Card title="数据源管理" className="nv-page-section">
        {sources.isLoading ? (
          <div className="nv-page-loading">
            <Spin />
          </div>
        ) : (
        <Table
          size="middle"
          scroll={{ x: 960 }}
          rowKey="service_code"
          dataSource={sources.data ?? []}
          pagination={false}
          columns={[
            { title: '服务', dataIndex: 'display_name' },
            { title: '类型', dataIndex: 'service_type' },
            { title: '状态', dataIndex: 'status', render: (v: string) => <Tag>{v}</Tag> },
            { title: '最近同步', dataIndex: 'last_sync_at', render: (v: string | null) => v || '从未同步' },
            { title: '最近结果', dataIndex: 'last_sync_status', render: (v: string | null) => v || '-' },
            { title: '错误', dataIndex: 'last_error', render: (v: string | null) => v || '-' },
            {
              title: '操作',
              render: (_, row) =>
                me.data?.platform_role === 'ADMIN' ? (
                  <Button
                    type="primary"
                    loading={sync.isPending && sync.variables === row.service_code}
                    onClick={() => sync.mutate(row.service_code)}
                  >
                    同步{tenantId ? '当前租户' : '全部授权租户'}
                  </Button>
                ) : (
                  '只读'
                ),
            },
          ]}
        />
        )}
      </Card>
      <Card title="同步健康状态" className="nv-page-section">
        <Table
          size="middle"
          scroll={{ x: 860 }}
          rowKey={(row) => `${row.source_service}-${row.tenant_id}-${row.stream_name}`}
          dataSource={((health.data?.cursors as Array<Record<string, unknown>>) ?? []) as Array<{
            source_service: string;
            tenant_id: number;
            stream_name: string;
            lag_seconds: number | null;
            last_item_count: number;
            updated_at: string | null;
          }>}
          pagination={false}
          locale={{ emptyText: '还没有游标。完成一次同步后会出现延迟统计。' }}
          columns={[
            { title: '服务', dataIndex: 'source_service' },
            { title: '租户', dataIndex: 'tenant_id' },
            { title: '数据流', dataIndex: 'stream_name' },
            { title: '最近条数', dataIndex: 'last_item_count' },
            {
              title: '延迟(秒)',
              dataIndex: 'lag_seconds',
              render: (v: number | null) => (v == null ? '无数据' : v),
            },
            { title: '游标更新时间', dataIndex: 'updated_at', render: (v: string | null) => v || '-' },
          ]}
        />
      </Card>
      <Card title="同步记录" className="nv-page-section">
        <Table
          size="middle"
          scroll={{ x: 960 }}
          rowKey="id"
          dataSource={jobs.data?.items ?? []}
          pagination={{ total: jobs.data?.total, pageSize: jobs.data?.page_size }}
          columns={[
            { title: 'ID', dataIndex: 'id' },
            { title: '服务', dataIndex: 'source_service' },
            { title: '状态', dataIndex: 'status', render: (v: string) => <Tag>{v}</Tag> },
            {
              title: '数量',
              dataIndex: 'stats',
              render: (stats: Record<string, unknown>) =>
                `租户 ${Number(stats?.tenants ?? 0)} / 事件 ${Number(stats?.events_upserted ?? 0)} / 指标 ${Number(stats?.metrics_upserted ?? 0)}`,
            },
            { title: '创建时间', dataIndex: 'created_at' },
            { title: '错误', dataIndex: 'error_message', render: (v: string | null) => v || '-' },
            {
              title: '操作',
              render: (_, row) =>
                me.data?.platform_role === 'ADMIN' && (row.status === 'FAILED' || row.status === 'PARTIAL') ? (
                  <Button
                    type="link"
                    onClick={() =>
                      retrySyncJob(row.id).then(() => {
                        void client.invalidateQueries({ queryKey: ['sync-jobs'] });
                        void client.invalidateQueries({ queryKey: ['sync-health'] });
                      })
                    }
                  >
                    重试
                  </Button>
                ) : (
                  '-'
                ),
            },
          ]}
        />
      </Card>
    </section>
  );
}

export function MetricsPage() {
  const tenantId = useFilterStore((s) => s.tenantId);
  const [runId, setRunId] = useState('');
  const metrics = useQuery({ queryKey: ['metrics', tenantId], queryFn: getMetrics });
  const events = useQuery({
    queryKey: ['events', tenantId, runId],
    queryFn: () => getEvents(runId ? { run_id: runId } : undefined),
  });
  const navigate = useNavigate();
  return (
    <section className="nv-page">
      <header className="nv-page-header">
        <div>
          <h1>业务及 AI 指标</h1>
          <p>查看同步后的指标与运行事件，可按 Run ID 过滤。</p>
        </div>
      </header>
      <Card title="业务及 AI 指标" className="nv-page-section">
        {metrics.isLoading ? (
          <div className="nv-page-loading">
            <Spin />
          </div>
        ) : (
        <Table
          size="middle"
          scroll={{ x: 860 }}
          rowKey="id"
          dataSource={metrics.data ?? []}
          columns={[
            { title: '服务', dataIndex: 'source_service' },
            { title: '租户', dataIndex: 'tenant_id' },
            { title: '指标', dataIndex: 'metric_key' },
            {
              title: '值',
              render: (_, row) =>
                row.availability === 'AVAILABLE'
                  ? `${row.metric_value ?? '-'}${row.currency ? ` ${row.currency}` : ''}`
                  : row.unavailable_reason || '不可用',
            },
            { title: '采集时间', dataIndex: 'captured_at' },
          ]}
        />
        )}
      </Card>
      <Card title="筛选条件" size="small" className="nv-page-section">
        <Form layout="inline" className="nv-filter-bar">
          <Form.Item>
            <Input.Search
              placeholder="按 Run ID 过滤"
              allowClear
              onSearch={setRunId}
              style={{ width: 240 }}
            />
          </Form.Item>
        </Form>
      </Card>
      <Card title="运行事件" className="nv-page-section">
        <Table
          size="middle"
          scroll={{ x: 960 }}
          rowKey="id"
          dataSource={events.data?.items ?? []}
          pagination={{ total: events.data?.total }}
          columns={[
            { title: '服务', dataIndex: 'source_service' },
            { title: '类型', dataIndex: 'event_type' },
            { title: 'Run ID', dataIndex: 'run_id' },
            { title: 'Trace', dataIndex: 'trace_id' },
            { title: '发生时间', dataIndex: 'occurred_at' },
            {
              title: '源记录',
              dataIndex: 'source_record_id',
              render: (v: string) => (
                <Button type="link" onClick={() => navigate(`/data/metrics?run=${v}`)}>
                  {v}
                </Button>
              ),
            },
          ]}
        />
      </Card>
    </section>
  );
}
