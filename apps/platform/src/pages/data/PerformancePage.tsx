import { useQuery } from '@tanstack/react-query';
import { Card, Descriptions, Empty, Select, Spin, Table } from 'antd';
import { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { getPerformance } from '@/api/platform';
import { useFilterStore } from '@/stores/filter-store';

function display(value: unknown) {
  return value == null ? '无数据' : String(value);
}

export function PerformancePage() {
  const tenantId = useFilterStore((s) => s.tenantId);
  const navigate = useNavigate();
  const [hours, setHours] = useState(24);
  const [sourceService, setSourceService] = useState<string | undefined>();
  const query = useQuery({
    queryKey: ['performance', tenantId, hours, sourceService],
    queryFn: () => getPerformance(hours, { source_service: sourceService }),
  });
  if (query.isLoading) return <Spin />;
  if (query.error) return <Card>加载失败：{(query.error as Error).message}</Card>;
  const data = query.data ?? {};
  if (!data.sample_size) {
    return (
      <Card title="性能分析">
        <Empty description={String(data.note || '选定范围内没有重建后的 Trace')} />
      </Card>
    );
  }
  const services = (data.by_service as Array<Record<string, unknown>>) ?? [];
  const slow = (data.slow_requests as Array<Record<string, unknown>>) ?? [];
  return (
    <div className="space-y-4">
      <Card
        title="性能分析"
        extra={
          <span className="inline-flex gap-2">
            <Select
              allowClear
              placeholder="全部服务"
              style={{ width: 140 }}
              value={sourceService}
              onChange={setSourceService}
              options={[
                { value: 'copilot', label: 'copilot' },
                { value: 'knowledge', label: 'knowledge' },
                { value: 'erp', label: 'erp' },
              ]}
            />
            <Select
              value={hours}
              onChange={setHours}
              options={[
                { value: 1, label: '近 1 小时' },
                { value: 24, label: '近 24 小时' },
                { value: 168, label: '近 7 天' },
              ]}
            />
          </span>
        }
      >
        <p>{String(data.note ?? '')}</p>
        <Descriptions bordered column={2}>
          <Descriptions.Item label="样本数">{display(data.sample_size)}</Descriptions.Item>
          <Descriptions.Item label="窗口(小时)">{display(data.window_hours)}</Descriptions.Item>
          <Descriptions.Item label="请求量">{display(data.request_count)}</Descriptions.Item>
          <Descriptions.Item label="吞吐(/小时)">{display(data.throughput_per_hour)}</Descriptions.Item>
          <Descriptions.Item label="成功率">{display(data.success_rate)}</Descriptions.Item>
          <Descriptions.Item label="错误率">{display(data.failure_rate)}</Descriptions.Item>
          <Descriptions.Item label="平均耗时(ms)">{display(data.avg_ms)}</Descriptions.Item>
          <Descriptions.Item label="系统 P50(ms)">{display(data.p50_ms)}</Descriptions.Item>
          <Descriptions.Item label="系统 P95(ms)">{display(data.p95_ms)}</Descriptions.Item>
          <Descriptions.Item label="系统 P99(ms)">{display(data.p99_ms)}</Descriptions.Item>
          <Descriptions.Item label="LLM P95(ms)">{display(data.llm_p95_ms)}</Descriptions.Item>
          <Descriptions.Item label="Tool P95(ms)">{display(data.tool_p95_ms)}</Descriptions.Item>
          <Descriptions.Item label="RAG Vector P95">{display(data.rag_vector_p95_ms)}</Descriptions.Item>
          <Descriptions.Item label="RAG Keyword P95">{display(data.rag_keyword_p95_ms)}</Descriptions.Item>
          <Descriptions.Item label="RAG Rerank P95">{display(data.rag_rerank_p95_ms)}</Descriptions.Item>
          <Descriptions.Item label="首 Token P95">{display(data.first_token_p95_ms)}</Descriptions.Item>
          <Descriptions.Item label="模型调用">{display(data.model_call_count)}</Descriptions.Item>
          <Descriptions.Item label="工具调用">{display(data.tool_call_count)}</Descriptions.Item>
          <Descriptions.Item label="Token">{display(data.token_usage)}</Descriptions.Item>
          <Descriptions.Item label="估算成本">{display(data.estimated_cost)}</Descriptions.Item>
        </Descriptions>
      </Card>
      <Card title="服务耗时排行">
        <Table
          rowKey="source_service"
          dataSource={services}
          pagination={false}
          columns={[
            { title: '服务', dataIndex: 'source_service' },
            { title: '请求数', dataIndex: 'request_count' },
            { title: '错误率', dataIndex: 'error_rate' },
            { title: '平均(ms)', dataIndex: 'avg_ms' },
            { title: '本服务 P95', dataIndex: 'p95_ms' },
            { title: '说明', dataIndex: 'note' },
          ]}
        />
      </Card>
      <Card title="慢请求排行">
        <Table
          rowKey={(row) => `${row.source_service}-${row.trace_id}`}
          dataSource={slow}
          pagination={false}
          columns={[
            { title: '服务', dataIndex: 'source_service' },
            { title: '耗时(ms)', dataIndex: 'duration_ms' },
            { title: '状态', dataIndex: 'status' },
            {
              title: '打开',
              render: (_, row) => (
                <a
                  onClick={() =>
                    navigate(
                      `/data/traces/${row.source_service}/${row.tenant_id}/${encodeURIComponent(String(row.trace_id))}`,
                    )
                  }
                >
                  Trace
                </a>
              ),
            },
          ]}
        />
      </Card>
    </div>
  );
}
