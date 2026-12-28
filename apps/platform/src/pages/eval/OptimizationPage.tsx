import { useQuery } from '@tanstack/react-query';
import { Alert, Button, Card, Empty, Spin, Statistic } from 'antd';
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
  const data = query.data ?? {};
  const empty = Boolean(data.empty);
  return (
    <section className="nv-page">
      <header className="nv-page-header">
        <div>
          <h1>持续优化</h1>
          <p>线上失败 → 治理样本 → 冻结回归集 → 真实候选评测 → 质量门禁。</p>
        </div>
      </header>
      {query.error ? (
        <Alert type="error" showIcon title={(query.error as Error).message} />
      ) : (
        <Card title="闭环状态" className="nv-page-section">
          {query.isLoading ? (
            <div className="nv-page-loading">
              <Spin />
            </div>
          ) : (
            <>
              <p style={{ margin: 0, marginBottom: empty ? 0 : 16, color: 'var(--nv-text-secondary)', fontSize: 13 }}>
                统计来自当前授权租户的真实数据，无数据不填充虚构值。
              </p>
              {empty ? (
                <Empty description="还没有待处理失败、待审核样本或门禁记录。" />
              ) : (
                <div className="nv-stat-grid">
                  <Statistic title="待处理失败" value={Number(data.pending_failures || 0)} />
                  <Statistic title="待审核样本" value={Number(data.pending_review || 0)} />
                  <Statistic title="待验证修复" value={Number(data.pending_verify || 0)} />
                  <Statistic title="门禁失败/不确定" value={Number(data.gate_failed || 0)} />
                  <Statistic title="已验证案例" value={Number(data.verified || 0)} />
                </div>
              )}
            </>
          )}
        </Card>
      )}
      <Card title="快捷入口" className="nv-page-section">
        <div className="nv-actions">
          <Button onClick={() => navigate('/eval/regression')}>回归案例</Button>
          <Button onClick={() => navigate('/data/governance/samples')}>样本工作台</Button>
          <Button onClick={() => navigate('/eval/compare')}>版本对比</Button>
          <Button onClick={() => navigate('/eval/releases')}>发布评估</Button>
          <Button type="primary" onClick={() => navigate('/eval/experiments')}>
            优化实验
          </Button>
        </div>
      </Card>
    </section>
  );
}
