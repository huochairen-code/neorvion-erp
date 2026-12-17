import { useQuery } from '@tanstack/react-query';
import { Card, Col, Row, Spin, Statistic, Table, Tag } from 'antd';
import { getOverview } from '@/api/platform';
import { useFilterStore } from '@/stores/filter-store';

export function OverviewPage() {
  const tenantId = useFilterStore((s) => s.tenantId);
  const query = useQuery({ queryKey: ['overview', tenantId], queryFn: getOverview });
  if (query.isLoading) return <Spin />;
  if (query.error) return <Card>加载失败：{(query.error as Error).message}</Card>;
  const data = query.data ?? {};
  const sources = (data.sources as Array<Record<string, string | null>>) ?? [];
  return (
    <div className="space-y-4">
      <Row gutter={16}>
        <Col span={6}>
          <Card>
            <Statistic title="授权租户" value={Number(data.tenant_count ?? 0)} />
          </Card>
        </Col>
        <Col span={6}>
          <Card>
            <Statistic title="评测对象" value={Number(data.eval_target_count ?? 0)} />
          </Card>
        </Col>
        <Col span={6}>
          <Card>
            <Statistic title="评测任务" value={Number(data.eval_job_count ?? 0)} />
          </Card>
        </Col>
        <Col span={6}>
          <Card>
            <Statistic title="安全事件" value={Number(data.security_event_count ?? 0)} />
          </Card>
        </Col>
      </Row>
      <Card title="数据源">
        <Table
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
            { title: '最近同步', dataIndex: 'last_sync_at', render: (v: string | null) => v || '从未同步' },
            { title: '错误', dataIndex: 'last_error', render: (v: string | null) => v || '-' },
          ]}
        />
      </Card>
    </div>
  );
}
