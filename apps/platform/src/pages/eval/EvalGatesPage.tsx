import { useMutation, useQuery } from '@tanstack/react-query';
import { Alert, App, Button, Card, Form, InputNumber, Spin, Table, Tag } from 'antd';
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
  return (
    <section className="nv-page">
      <header className="nv-page-header">
        <div>
          <h1>质量门禁</h1>
          <p>查询 CI/CD 候选门禁结果，不把历史重评当成新代码已通过。</p>
        </div>
      </header>
      {query.error ? <Alert type="error" showIcon title={(query.error as Error).message} /> : null}
      <Card title="CI/CD 门禁查询" className="nv-page-section">
        <Form layout="inline" className="nv-filter-bar" onFinish={(values) => lookup.mutate(Number(values.candidate_job_id))}>
          <Form.Item name="candidate_job_id" label="候选评测任务 ID" rules={[{ required: true }]}>
            <InputNumber min={1} />
          </Form.Item>
          <Form.Item>
          <Button type="primary" htmlType="submit" loading={lookup.isPending}>
            查询
          </Button>
          </Form.Item>
        </Form>
        {lookup.data ? (
          <pre className="nv-code" style={{ marginTop: 16 }}>{JSON.stringify(lookup.data, null, 2)}</pre>
        ) : null}
      </Card>
      <Card title="质量门禁结果" className="nv-page-section">
        {query.isLoading ? (
          <div className="nv-page-loading">
            <Spin />
          </div>
        ) : (
        <Table
          size="middle"
          scroll={{ x: 960 }}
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
        )}
      </Card>
    </section>
  );
}
