import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { App, Button, Card, Form, Input, Spin, Table, Tag } from 'antd';
import { confirmRegressionCase, createRegressionCase, getRegressionCases } from '@/api/platform';
import { useFilterStore } from '@/stores/filter-store';

export function EvalRegressionPage() {
  const { message } = App.useApp();
  const client = useQueryClient();
  const tenantId = useFilterStore((s) => s.tenantId);
  const query = useQuery({ queryKey: ['regression', tenantId], queryFn: () => getRegressionCases() });
  const create = useMutation({
    mutationFn: createRegressionCase,
    onSuccess: () => {
      message.success('已创建草稿，需人工确认');
      void client.invalidateQueries({ queryKey: ['regression'] });
    },
    onError: (error: Error) => message.error(error.message),
  });
  const confirm = useMutation({
    mutationFn: ({ id, status }: { id: number; status: string }) => confirmRegressionCase(id, status),
    onSuccess: () => {
      message.success('已更新确认状态');
      void client.invalidateQueries({ queryKey: ['regression'] });
    },
    onError: (error: Error) => message.error(error.message),
  });
  if (query.isLoading) return <Spin />;
  return (
    <div className="space-y-4">
      <Card title="从失败样本创建回归候选">
        <Form
          layout="vertical"
          onFinish={(values) =>
            create.mutate({
              job_id: values.job_id ? Number(values.job_id) : undefined,
              source_case_id: values.source_case_id,
              trace_id: values.trace_id,
              question: values.question,
              failure_summary: values.failure_summary,
            })
          }
        >
          <Form.Item name="job_id" label="评测任务 ID">
            <Input />
          </Form.Item>
          <Form.Item name="source_case_id" label="案例 ID">
            <Input />
          </Form.Item>
          <Form.Item name="trace_id" label="Trace ID">
            <Input />
          </Form.Item>
          <Form.Item name="question" label="原始问题" rules={[{ required: true }]}>
            <Input />
          </Form.Item>
          <Form.Item name="failure_summary" label="失败表现" rules={[{ required: true }]}>
            <Input.TextArea rows={3} />
          </Form.Item>
          <Button type="primary" htmlType="submit" loading={create.isPending}>
            创建草稿
          </Button>
        </Form>
      </Card>
      <Card title="回归案例">
        <Table
          rowKey="id"
          dataSource={query.data?.items ?? []}
          columns={[
            { title: '问题', dataIndex: 'question' },
            { title: '失败摘要', dataIndex: 'failure_summary' },
            {
              title: '状态',
              dataIndex: 'confirmation_status',
              render: (v: string) => <Tag>{v}</Tag>,
            },
            { title: '归因', dataIndex: 'attribution_code' },
            {
              title: '确认',
              render: (_, row) =>
                row.confirmation_status === 'DRAFT' ? (
                  <>
                    <Button type="link" onClick={() => confirm.mutate({ id: Number(row.id), status: 'CONFIRMED' })}>
                      确认
                    </Button>
                    <Button type="link" onClick={() => confirm.mutate({ id: Number(row.id), status: 'REJECTED' })}>
                      拒绝
                    </Button>
                  </>
                ) : (
                  '-'
                ),
            },
          ]}
        />
      </Card>
    </div>
  );
}
