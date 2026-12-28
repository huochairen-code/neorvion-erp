import { useQuery } from '@tanstack/react-query';
import { Button, Card, Empty, Spin, Statistic } from 'antd';
import { useNavigate } from 'react-router-dom';
import { getOptimizationOverview } from '@/api/platform';
import { useFilterStore } from '@/stores/filter-store';

export function OptimizationPage() {
  const tenantId = useFilterStore((s) => s.tenantId);
  const navigate = useNavigate();
  const query = useQuery({
    queryKey: ['optimization-overview', tenantId],
    queryFn: getOptimizationOverview,
  });
  if (query.isLoading) return <Spin />;
  if (query.error) return <Card>加载失败：{(query.error as Error).message}</Card>;
  const data = query.data ?? {};
  const empty = Boolean(data.empty);
  return (
    <div className="space-y-4">
      <Card title="持续优化闭环">
        <p className="mb-4 text-sm text-[color:var(--nv-text-secondary)]">
          线上失败 → 治理样本 → 冻结回归集 → 真实候选评测 → 质量门禁。统计来自当前授权租户的真实数据，无数据不填充虚构值。
        </p>
        {empty ? (
          <Empty description="还没有待处理失败、待审核样本或门禁记录。" />
        ) : (
          <div className="grid grid-cols-2 gap-4 md:grid-cols-5">
            <Statistic title="待处理失败" value={Number(data.pending_failures || 0)} />
            <Statistic title="待审核样本" value={Number(data.pending_review || 0)} />
            <Statistic title="待验证修复" value={Number(data.pending_verify || 0)} />
            <Statistic title="门禁失败/不确定" value={Number(data.gate_failed || 0)} />
            <Statistic title="已验证案例" value={Number(data.verified || 0)} />
          </div>
        )}
      </Card>
      <Card title="快捷入口">
        <Button className="mr-2" onClick={() => navigate('/eval/regression')}>
          回归案例
        </Button>
        <Button className="mr-2" onClick={() => navigate('/data/governance/samples')}>
          样本工作台
        </Button>
        <Button className="mr-2" onClick={() => navigate('/eval/compare')}>
          版本对比
        </Button>
        <Button className="mr-2" onClick={() => navigate('/eval/releases')}>
          发布评估
        </Button>
        <Button type="primary" onClick={() => navigate('/eval/experiments')}>
          优化实验
        </Button>
      </Card>
    </div>
  );
}
