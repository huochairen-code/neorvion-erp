import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Alert, App, Button, Card, Form, InputNumber, Spin, Table, Tag } from 'antd';
import { compareEvalJobs, getEvalComparisons, getEvalJobs } from '@/api/platform';
import { useFilterStore } from '@/stores/filter-store';

function rateText(value: unknown) {
  if (typeof value !== 'number') return '-';
  return `${Math.round(value * 100)}%`;
}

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
  return (
    <section className="nv-page">
      <header className="nv-page-header">
        <div>
          <h1>版本对比</h1>
          <p>数据集、评测模式、覆盖范围或评估器版本变化时会标记为不可直接比较。</p>
        </div>
      </header>
      <Alert
        type="info"
        showIcon
        message="历史证据重评不能证明新代码已改善。实验通过仍需验证待发布候选版本。"
      />
      <Card title="选择两次评测运行" className="nv-page-section">
        <Form
          layout="inline"
          className="nv-filter-bar"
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
          <Form.Item>
          <Button type="primary" htmlType="submit" loading={compare.isPending}>
            对比
          </Button>
          </Form.Item>
        </Form>
      </Card>
      <Card title="可对比任务" className="nv-page-section">
        {jobs.isLoading ? (
          <div className="nv-page-loading">
            <Spin />
          </div>
        ) : (
        <Table
          size="middle"
          scroll={{ x: 860 }}
          rowKey="id"
          dataSource={jobs.data?.items ?? []}
          columns={[
            { title: 'ID', dataIndex: 'id' },
            { title: '服务', dataIndex: 'source_service' },
            { title: '模式', dataIndex: 'execution_kind' },
            { title: '覆盖', dataIndex: 'coverage_scope' },
            { title: '状态', dataIndex: 'status' },
            { title: '门禁', dataIndex: 'gate_status' },
          ]}
        />
        )}
      </Card>
      <Card title="对比结果" className="nv-page-section">
        <Table
          size="middle"
          scroll={{ x: 960 }}
          rowKey="id"
          expandable={{
            expandedRowRender: (row) => {
              const summary = (row.summary as Record<string, unknown>) || {};
              const pass = (summary.pass_rate as Record<string, unknown>) || {};
              const dims = (summary.dimensions as Record<string, Record<string, unknown>>) || {};
              const latency = (summary.latency_ms as Record<string, unknown>) || {};
              return (
                <div className="nv-stack">
                  <p>
                    通过率 {rateText(pass.baseline)} → {rateText(pass.candidate)}
                    {typeof pass.delta === 'number' ? `（Δ ${Math.round(Number(pass.delta) * 100)} pt）` : ''}
                    {' '}持续通过 {String(summary.still_passing ?? 0)} · 成功修复 {String(summary.fixed ?? 0)} · 新增回归{' '}
                    {String(summary.new_failures ?? 0)} · 持续失败 {String(summary.still_failing ?? 0)} · 未执行{' '}
                    {String(summary.not_run ?? 0)}
                  </p>
                  <p>
                    时延 P50 {String(latency.baseline_p50 ?? '-')} → {String(latency.candidate_p50 ?? '-')} · 样本{' '}
                    {String(latency.baseline_sample_size ?? 0)} / {String(latency.candidate_sample_size ?? 0)}
                  </p>
                  {Object.keys(dims).length ? (
                    <Table
                      size="small"
                      pagination={false}
                      rowKey="key"
                      dataSource={Object.entries(dims).map(([key, value]) => ({ key, ...value }))}
                      columns={[
                        { title: '维度', dataIndex: 'key' },
                        { title: 'Baseline', dataIndex: 'baseline', render: rateText },
                        { title: 'Candidate', dataIndex: 'candidate', render: rateText },
                        {
                          title: '变化',
                          dataIndex: 'delta',
                          render: (v: number | null) => (typeof v === 'number' ? `${Math.round(v * 100)} pt` : '-'),
                        },
                      ]}
                    />
                  ) : null}
                </div>
              );
            },
          }}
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
                v
                  ? `匹配 ${v.matched ?? 0}，修复 ${v.fixed ?? 0}，新增失败 ${v.new_failures ?? 0}，持续失败 ${v.still_failing ?? 0}`
                  : '-',
            },
          ]}
        />
      </Card>
    </section>
  );
}
