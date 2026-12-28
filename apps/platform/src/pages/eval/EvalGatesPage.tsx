import { useMutation, useQuery } from '@tanstack/react-query';
import { App, Button, Card, Form, InputNumber, Spin, Table, Tag } from 'antd';
import { getGateResults, queryGate } from '@/api/platform';
import { useFilterStore } from '@/stores/filter-store';

export function EvalGatesPage() {
  const { message } = App.useApp();
  const tenantId = useFilterStore((s) => s.tenantId);
  const query = useQuery({ queryKey: ['eval-gates', tenantId], queryFn: () => getGateResults() });
  const lookup = useMutation({
    mutationFn: (id: number) => queryGate(id),
    onError: (error: Error) => message.error(error.message),
  });
  if (query.isLoading) return <Spin />;
  if (query.error) return <Card>加载失败：{(query.error as Error).message}</Card>;
  return (
    <div className="space-y-4">
      <Card title="CI/CD 门禁查询">
        <Form layout="inline" onFinish={(values) => lookup.mutate(Number(values.candidate_job_id))}>
          <Form.Item name="candidate_job_id" label="候选评测任务 ID" rules={[{ required: true }]}>
            <InputNumber min={1} />
          </Form.Item>
          <Button type="primary" htmlType="submit" loading={lookup.isPending}>
            查询
          </Button>
        </Form>
        {lookup.data ? (
          <pre className="mt-3 overflow-auto text-xs">{JSON.stringify(lookup.data, null, 2)}</pre>
        ) : null}
      </Card>
      <Card title="质量门禁结果">
        <Table
          rowKey="id"
          dataSource={query.data?.items ?? []}
          columns={[
            { title: 'ID', dataIndex: 'id' },
            { title: '候选任务', dataIndex: 'candidate_job_id' },
            { title: '基线', dataIndex: 'baseline_job_id' },
            {
              title: '结果',
              dataIndex: 'status',
              render: (v: string) => (
                <Tag color={v === 'PASSED' ? 'green' : v === 'FAILED' ? 'red' : 'orange'}>{v}</Tag>
              ),
            },
            { title: '原因', dataIndex: 'reason' },
            { title: '策略版本', dataIndex: 'policy_version' },
            { title: '失败规则', dataIndex: 'failed_rules', render: (v: unknown) => (Array.isArray(v) ? v.length : 0) },
          ]}
        />
      </Card>
    </div>
  );
}
