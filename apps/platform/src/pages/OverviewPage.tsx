import { useQuery } from '@tanstack/react-query';
import { Alert, Card, Spin, Statistic, Table, Tag } from 'antd';
import { getOverview } from '@/api/platform';
import { useFilterStore } from '@/stores/filter-store';

export function OverviewPage() {
  const tenantId = useFilterStore((s) => s.tenantId);
  const query = useQuery({ queryKey: ['overview', tenantId], queryFn: getOverview });
  const data = query.data ?? {};
  const sources = (data.sources as Array<Record<string, string | null>>) ?? [];
  return (
    <section className="nv-page">
      <header className="nv-page-header">
        <div>
          <h1>平台总览</h1>
          <p>查看授权租户、评测规模、安全事件与数据源同步状态。</p>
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
          <div className="nv-stat-grid">
            <Card className="nv-page-section">
              <Statistic title="授权租户" value={Number(data.tenant_count ?? 0)} />
            </Card>
            <Card className="nv-page-section">
              <Statistic title="评测对象" value={Number(data.eval_target_count ?? 0)} />
            </Card>
            <Card className="nv-page-section">
              <Statistic title="评测任务" value={Number(data.eval_job_count ?? 0)} />
            </Card>
            <Card className="nv-page-section">
              <Statistic title="安全事件" value={Number(data.security_event_count ?? 0)} />
            </Card>
          </div>
          <Card title="数据源" className="nv-page-section">
            <Table
              size="middle"
              scroll={{ x: 720 }}
              rowKey="service_code"
              pagination={false}
              dataSource={sources}
              columns={[
                { title: '服务', dataIndex: 'service_code' },
                {
                  title: '状态',
                  dataIndex: 'status',
                  render: (value: string) => <Tag>{value}</Tag>,
                },
                {
                  title: '最近同步',
                  dataIndex: 'last_sync_at',
                  render: (v: string | null) => v || '从未同步',
                },
                { title: '错误', dataIndex: 'last_error', render: (v: string | null) => v || '-' },
              ]}
            />
          </Card>
        </>
      )}
    </section>
  );
}
