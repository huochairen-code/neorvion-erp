import { useQuery } from '@tanstack/react-query';
import { Card, Empty, Spin, Table, Tag } from 'antd';
import { useNavigate, useParams } from 'react-router-dom';
import { getTrace, getTraces, type TraceRow } from '@/api/platform';
import { useFilterStore } from '@/stores/filter-store';

export function RuntimePage() {
  const tenantId = useFilterStore((s) => s.tenantId);
  const navigate = useNavigate();
  const query = useQuery({ queryKey: ['traces', tenantId], queryFn: () => getTraces(1) });
  if (query.isLoading) return <Spin />;
  if (query.error) return <Card>加载失败：{(query.error as Error).message}</Card>;
  const rows = query.data?.items ?? [];
  return (
    <Card title="AI 运行记录">
      {rows.length === 0 ? (
        <Empty description="还没有重建后的执行视图。请先同步 Copilot 或 Knowledge。" />
      ) : (
        <Table
          rowKey={(row) => `${row.source_service}-${row.tenant_id}-${row.trace_id}`}
          dataSource={rows}
          pagination={{ total: query.data?.total, pageSize: query.data?.page_size }}
          columns={[
            { title: '服务', dataIndex: 'source_service' },
            { title: 'Trace', dataIndex: 'trace_id' },
            { title: '视图', dataIndex: 'view_kind', render: (v: string) => <Tag>{v}</Tag> },
            { title: '状态', dataIndex: 'status' },
            { title: '耗时(ms)', dataIndex: 'duration_ms', render: (v: number | null) => v ?? '无数据' },
            { title: 'Token', dataIndex: 'token_usage', render: (v: number | null) => v ?? '无数据' },
            {
              title: '详情',
              render: (_, row: TraceRow) => (
                <a
                  onClick={() =>
                    navigate(`/data/traces/${row.source_service}/${row.tenant_id}/${encodeURIComponent(row.trace_id)}`)
                  }
                >
                  查看执行链路
                </a>
              ),
            },
          ]}
        />
      )}
    </Card>
  );
}

export function TraceDetailPage() {
  const navigate = useNavigate();
  const tenantId = useFilterStore((s) => s.tenantId);
  const { source = '', tenantId: tenantParam, traceId = '' } = useParams();
  const tenant = Number(tenantParam);
  const query = useQuery({
    queryKey: ['trace', source, tenant, traceId, tenantId],
    queryFn: () => getTrace(source, tenant, traceId),
  });
  if (query.isLoading) return <Spin />;
  if (query.error) return <Card>加载失败：{(query.error as Error).message}</Card>;
  const data = query.data ?? {};
  const spans = (data.spans as Array<Record<string, unknown>>) ?? [];
  const maxDuration = Math.max(1, ...spans.map((item) => Number(item.duration_ms || 0)));
  return (
    <div className="space-y-4">
      <Card title="Trace 执行详情" extra={<a onClick={() => navigate('/data/runtime')}>返回运行记录</a>}>
        <p>{String(data.note ?? '')}</p>
        <p>
          状态 {String((data.trace as Record<string, unknown> | undefined)?.status ?? '-')}，耗时{' '}
          {String((data.trace as Record<string, unknown> | undefined)?.duration_ms ?? '无数据')} ms
        </p>
      </Card>
      <Card title="时间轴">
        {spans.length === 0 ? (
          <Empty description="没有可展示的 Span" />
        ) : (
          <Table
            rowKey="span_id"
            dataSource={spans}
            pagination={false}
            columns={[
              { title: '步骤', dataIndex: 'operation_name' },
              { title: '状态', dataIndex: 'status' },
              { title: '开始', dataIndex: 'start_time' },
              { title: '耗时(ms)', dataIndex: 'duration_ms', render: (v: number | null) => v ?? '无数据' },
              { title: '模型/工具', render: (_, row) => String(row.model_name || row.tool_name || '-') },
              {
                title: '瀑布',
                render: (_, row) => (
                  <div className="h-3 bg-[color:var(--nv-border)]">
                    <div
                      className="h-3 bg-blue-500"
                      style={{ width: `${Math.max(4, (Number(row.duration_ms || 0) / maxDuration) * 100)}%` }}
                    />
                  </div>
                ),
              },
            ]}
          />
        )}
      </Card>
    </div>
  );
}
