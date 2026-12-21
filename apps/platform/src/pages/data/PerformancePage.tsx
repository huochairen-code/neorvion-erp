import { useQuery } from '@tanstack/react-query';
import { Card, Descriptions, Empty, Spin } from 'antd';
import { getPerformance } from '@/api/platform';
import { useFilterStore } from '@/stores/filter-store';

function display(value: unknown) {
  return value == null ? '无数据' : String(value);
}

export function PerformancePage() {
  const tenantId = useFilterStore((s) => s.tenantId);
  const query = useQuery({ queryKey: ['performance', tenantId], queryFn: () => getPerformance(24) });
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
  return (
    <Card title="性能分析">
      <p>{String(data.note ?? '')}</p>
      <Descriptions bordered column={2}>
        <Descriptions.Item label="样本数">{display(data.sample_size)}</Descriptions.Item>
        <Descriptions.Item label="窗口(小时)">{display(data.window_hours)}</Descriptions.Item>
        <Descriptions.Item label="请求量">{display(data.request_count)}</Descriptions.Item>
        <Descriptions.Item label="成功率">{display(data.success_rate)}</Descriptions.Item>
        <Descriptions.Item label="失败率">{display(data.failure_rate)}</Descriptions.Item>
        <Descriptions.Item label="P50(ms)">{display(data.p50_ms)}</Descriptions.Item>
        <Descriptions.Item label="P95(ms)">{display(data.p95_ms)}</Descriptions.Item>
        <Descriptions.Item label="模型调用">{display(data.model_call_count)}</Descriptions.Item>
        <Descriptions.Item label="工具调用">{display(data.tool_call_count)}</Descriptions.Item>
        <Descriptions.Item label="Token">{display(data.token_usage)}</Descriptions.Item>
        <Descriptions.Item label="估算成本">{display(data.estimated_cost)}</Descriptions.Item>
        <Descriptions.Item label="取消次数">{display(data.cancelled_count)}</Descriptions.Item>
        <Descriptions.Item label="预算耗尽">{display(data.harness_budget_exhausted)}</Descriptions.Item>
      </Descriptions>
    </Card>
  );
}
