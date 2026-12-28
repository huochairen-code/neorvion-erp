import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { App, Button, Card, Form, Input, Spin, Table, Tag } from 'antd';
import {
  confirmRegressionCase,
  convertRegressionToSample,
  createRegressionCase,
  getMe,
  getRegressionCases,
  patchRegressionCase,
  scanCandidates,
} from '@/api/platform';
import { useFilterStore } from '@/stores/filter-store';

export function EvalRegressionPage() {
  const { message } = App.useApp();
  const client = useQueryClient();
  const tenantId = useFilterStore((s) => s.tenantId);
  const me = useQuery({ queryKey: ['platform-me'], queryFn: getMe });
  const query = useQuery({ queryKey: ['regression', tenantId], queryFn: () => getRegressionCases() });
  const scan = useMutation({
    mutationFn: () => scanCandidates(24),
    onSuccess: (data) => {
      message.success(`扫描完成，新增或更新 ${data.created_or_updated} 条`);
      void client.invalidateQueries({ queryKey: ['regression'] });
    },
    onError: (error: Error) => message.error(error.message),
  });
  const create = useMutation({
    mutationFn: createRegressionCase,
    onSuccess: () => {
      message.success('已创建草稿，需人工确认');
      void client.invalidateQueries({ queryKey: ['regression'] });
    },
    onError: (error: Error) => message.error(error.message),
  });
  const confirm = useMutation({
    mutationFn: ({
      id,
      status,
      summary,
    }: {
      id: number;
      status: string;
      summary?: string;
    }) =>
      confirmRegressionCase(id, status, {
        expected_origin: 'HUMAN',
        expected: status === 'CONFIRMED' ? { summary: summary || '人工确认的回归预期' } : undefined,
        promote: false,
        freeze: false,
      }),
    onSuccess: () => {
      message.success('已更新确认状态');
      void client.invalidateQueries({ queryKey: ['regression'] });
    },
    onError: (error: Error) => message.error(error.message),
  });
  return (
    <section className="nv-page">
      <header className="nv-page-header">
        <div>
          <h1>回归案例</h1>
          <p>从失败样本创建候选，需人工确认后才能进入回归集。</p>
        </div>
      </header>
      <Card title="从失败样本创建回归候选" className="nv-page-section">
        <Form
          layout="vertical"
          className="nv-form-stack"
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
      {me.data?.platform_role === 'ADMIN' ? (
        <Card title="扫描候选" size="small" className="nv-page-section">
          <div className="nv-actions">
          <Button type="primary" loading={scan.isPending} onClick={() => scan.mutate()}>
            从运行记录扫描候选案例
          </Button>
          </div>
        </Card>
      ) : null}
      <Card title="回归案例" className="nv-page-section">
        {query.isLoading ? (
          <div className="nv-page-loading">
            <Spin />
          </div>
        ) : (
        <Table
          size="middle"
          scroll={{ x: 1200 }}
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
            { title: '来源', dataIndex: 'source_kind' },
            { title: '归因', dataIndex: 'attribution_code' },
            { title: '次数', dataIndex: 'occurrence_count' },
            { title: '失败分类', dataIndex: 'failure_class' },
            { title: '修复状态', dataIndex: 'fix_status', render: (v: string) => <Tag>{v || '-'}</Tag> },
            {
              title: '确认',
              render: (_, row) =>
                row.confirmation_status === 'DRAFT' ? (
                  <div className="nv-actions">
                    <Button
                      type="link"
                      onClick={() =>
                        confirm.mutate({
                          id: Number(row.id),
                          status: 'CONFIRMED',
                          summary: String(row.failure_summary || row.question || ''),
                        })
                      }
                    >
                      确认
                    </Button>
                    <Button type="link" onClick={() => confirm.mutate({ id: Number(row.id), status: 'REJECTED' })}>
                      拒绝
                    </Button>
                    <Button
                      type="link"
                      onClick={() =>
                        convertRegressionToSample(Number(row.id)).then(() => {
                          message.success('已转入治理样本');
                          void client.invalidateQueries({ queryKey: ['regression'] });
                        }).catch((error: Error) => message.error(error.message))
                      }
                    >
                      转样本
                    </Button>
                  </div>
                ) : (
                  <Button
                    type="link"
                    onClick={() =>
                      patchRegressionCase(Number(row.id), { fix_status: 'FIXING' })
                        .then(() => {
                          message.success('已标记修复中');
                          void client.invalidateQueries({ queryKey: ['regression'] });
                        })
                        .catch((error: Error) => message.error(error.message))
                    }
                  >
                    修复中
                  </Button>
                ),
            },
          ]}
        />
        )}
      </Card>
    </section>
  );
}
