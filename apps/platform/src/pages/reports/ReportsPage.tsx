import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Alert, App, Button, Card, Empty, Select, Spin, Table, Tag } from 'antd';
import { useState } from 'react';
import { createReport, getMe, getReport, getReports } from '@/api/platform';
import { useFilterStore } from '@/stores/filter-store';

export function ReportsPage() {
  const { message } = App.useApp();
  const client = useQueryClient();
  const tenantId = useFilterStore((s) => s.tenantId);
  const me = useQuery({ queryKey: ['platform-me'], queryFn: getMe });
  const [kind, setKind] = useState('DAILY');
  const [selected, setSelected] = useState<number | null>(null);
  const list = useQuery({ queryKey: ['gov-reports', tenantId], queryFn: () => getReports() });
  const detail = useQuery({
    queryKey: ['gov-report', selected],
    queryFn: () => getReport(Number(selected)),
    enabled: selected != null,
  });
  const create = useMutation({
    mutationFn: () => createReport({ period_kind: kind }),
    onSuccess: () => {
      message.success('已生成报告');
      void client.invalidateQueries({ queryKey: ['gov-reports'] });
    },
    onError: (error: Error) => message.error(error.message),
  });
  return (
    <section className="nv-page">
      <header className="nv-page-header">
        <div>
          <h1>治理报告</h1>
          <p>按日/周生成 Markdown 治理报告，不填充虚构指标。</p>
        </div>
        {me.data?.platform_role === 'ADMIN' ? (
          <div className="nv-actions">
            <Select
              value={kind}
              style={{ width: 140 }}
              onChange={setKind}
              options={[
                { value: 'DAILY', label: '日报' },
                { value: 'WEEKLY', label: '周报' },
              ]}
            />
            <Button type="primary" loading={create.isPending} onClick={() => create.mutate()}>
              立即生成
            </Button>
          </div>
        ) : null}
      </header>
      {list.error ? <Alert type="error" showIcon title={(list.error as Error).message} /> : null}
      <Card title="历史报告" className="nv-page-section">
        {list.isLoading ? (
          <div className="nv-page-loading">
            <Spin />
          </div>
        ) : (
        <Table
          size="middle"
          scroll={{ x: 720 }}
          rowKey="id"
          dataSource={list.data?.items ?? []}
          onRow={(row) => ({ onClick: () => setSelected(Number(row.id)) })}
          columns={[
            { title: '标题', dataIndex: 'title' },
            { title: '周期', dataIndex: 'period_kind' },
            {
              title: '状态',
              dataIndex: 'status',
              render: (v: string) => <Tag>{v}</Tag>,
            },
            { title: '窗口开始', dataIndex: 'window_start' },
          ]}
        />
        )}
      </Card>
      <Card title={selected ? `报告 #${selected}` : '报告正文'} className="nv-page-section">
        {detail.isLoading ? (
          <div className="nv-page-loading">
            <Spin />
          </div>
        ) : detail.data?.content_markdown ? (
          <pre className="nv-code-plain">{String(detail.data.content_markdown)}</pre>
        ) : (
          <Empty description="选择一条历史报告查看 Markdown" />
        )}
      </Card>
    </section>
  );
}
