import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { App, Button, Card, Form, InputNumber, Spin, Table, Tag } from 'antd';
import { compareEvalJobs, getEvalComparisons, getEvalJobs } from '@/api/platform';
import { useFilterStore } from '@/stores/filter-store';

export function EvalComparePage() {
  const { message } = App.useApp();
  const client = useQueryClient();
  const tenantId = useFilterStore((s) => s.tenantId);
  const jobs = useQuery({ queryKey: ['eval-jobs', tenantId], queryFn: () => getEvalJobs() });
  const comparisons = useQuery({ queryKey: ['eval-comparisons', tenantId], queryFn: () => getEvalComparisons() });
  const compare = useMutation({
    mutationFn: compareEvalJobs,
    onSuccess: () => {
      message.success('已生成对比');
      void client.invalidateQueries({ queryKey: ['eval-comparisons'] });
    },
    onError: (error: Error) => message.error(error.message),
  });
  if (jobs.isLoading) return <Spin />;
  return (
    <div className="space-y-4">
      <Card title="选择两次评测运行">
        <Form
          layout="inline"
          onFinish={(values) =>
            compare.mutate({
              baseline_job_id: values.baseline_job_id,
              candidate_job_id: values.candidate_job_id,
            })
          }
        >
          <Form.Item name="baseline_job_id" label="Baseline" rules={[{ required: true }]}>
            <InputNumber min={1} />
          </Form.Item>
          <Form.Item name="candidate_job_id" label="Candidate" rules={[{ required: true }]}>
            <InputNumber min={1} />
          </Form.Item>
          <Button type="primary" htmlType="submit" loading={compare.isPending}>
            对比
          </Button>
        </Form>
        <Table
          className="mt-4"
          rowKey="id"
          dataSource={jobs.data?.items ?? []}
          columns={[
            { title: 'ID', dataIndex: 'id' },
            { title: '服务', dataIndex: 'source_service' },
            { title: '状态', dataIndex: 'status' },
            { title: '门禁', dataIndex: 'gate_status' },
          ]}
        />
      </Card>
      <Card title="对比结果">
        <Table
          rowKey="id"
          dataSource={comparisons.data?.items ?? []}
          columns={[
            { title: 'Baseline', dataIndex: 'baseline_job_id' },
            { title: 'Candidate', dataIndex: 'candidate_job_id' },
            {
              title: '可比较',
              dataIndex: 'comparable',
              render: (v: boolean) => <Tag color={v ? 'green' : 'orange'}>{v ? '可比较' : '不可直接比较'}</Tag>,
            },
            { title: '原因', dataIndex: 'incompatibility_reason', render: (v: string | null) => v || '-' },
            {
              title: '摘要',
              dataIndex: 'summary',
              render: (v: Record<string, number>) =>
                v ? `匹配 ${v.matched ?? 0}，修复 ${v.fixed ?? 0}，新增失败 ${v.new_failures ?? 0}` : '-',
            },
          ]}
        />
      </Card>
    </div>
  );
}
