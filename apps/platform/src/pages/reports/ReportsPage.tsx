import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { App, Button, Card, Empty, Select, Space, Spin, Table, Tag } from 'antd';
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
  if (list.isLoading) return <Spin />;
  if (list.error) return <Card>加载失败：{(list.error as Error).message}</Card>;
  return (
    <div className="space-y-4">
      <Card
        title="治理报告"
        extra={
          me.data?.platform_role === 'ADMIN' ? (
            <Space>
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
            </Space>
          ) : null
        }
      >
        <Table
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
      </Card>
      <Card title={selected ? `报告 #${selected}` : '报告正文'}>
        {detail.isLoading ? (
          <Spin />
        ) : detail.data?.content_markdown ? (
          <pre className="whitespace-pre-wrap text-sm">{String(detail.data.content_markdown)}</pre>
        ) : (
          <Empty description="选择一条历史报告查看 Markdown" />
        )}
      </Card>
    </div>
  );
}
