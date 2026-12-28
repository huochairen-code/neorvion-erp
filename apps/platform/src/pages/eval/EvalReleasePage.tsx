import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Alert, App, Button, Card, Form, Input, InputNumber, Space, Spin, Table, Tag } from 'antd';
import { createRelease, decideRelease, evaluateRelease, getEvalJobs, getMe, getReleases } from '@/api/platform';
import { useFilterStore } from '@/stores/filter-store';

export function EvalReleasePage() {
  const { message } = App.useApp();
  const client = useQueryClient();
  const tenantId = useFilterStore((s) => s.tenantId);
  const me = useQuery({ queryKey: ['platform-me'], queryFn: getMe });
  const releases = useQuery({ queryKey: ['eval-releases', tenantId], queryFn: () => getReleases() });
  const jobs = useQuery({ queryKey: ['eval-jobs', tenantId], queryFn: () => getEvalJobs() });
  const create = useMutation({
    mutationFn: createRelease,
    onSuccess: () => {
      message.success('已创建发布评估');
      void client.invalidateQueries({ queryKey: ['eval-releases'] });
    },
    onError: (error: Error) => message.error(error.message),
  });
  const evaluate = useMutation({
    mutationFn: evaluateRelease,
    onSuccess: () => {
      message.success('已执行门禁');
      void client.invalidateQueries({ queryKey: ['eval-releases'] });
    },
    onError: (error: Error) => message.error(error.message),
  });
  const decide = useMutation({
    mutationFn: ({ id, decision, reason }: { id: number; decision: string; reason: string }) =>
      decideRelease(id, decision, reason),
    onSuccess: () => {
      message.success('已记录决策');
      void client.invalidateQueries({ queryKey: ['eval-releases'] });
    },
    onError: (error: Error) => message.error(error.message),
  });
  const admin = me.data?.platform_role === 'ADMIN';
  return (
    <section className="nv-page">
      <header className="nv-page-header">
        <div>
          <h1>发布评估</h1>
          <p>把门禁结果绑定到候选版本。实验通过不等于允许发布。</p>
        </div>
      </header>
      {releases.error ? <Alert type="error" showIcon title={(releases.error as Error).message} /> : null}
      {admin ? (
        <Card title="创建发布评估" className="nv-page-section">
          <Form
            layout="vertical"
            className="nv-form-stack"
            onFinish={(values) =>
              create.mutate({
                name: values.name,
                candidate_label: values.candidate_label,
                baseline_job_id: values.baseline_job_id,
                candidate_job_id: values.candidate_job_id,
              })
            }
          >
            <Form.Item name="name" label="评估名称" rules={[{ required: true }]}>
              <Input />
            </Form.Item>
            <Form.Item name="candidate_label" label="候选版本标签">
              <Input placeholder="例如 copilot git sha 或配置摘要" />
            </Form.Item>
            <Form.Item name="baseline_job_id" label="基线评测任务">
              <InputNumber min={1} />
            </Form.Item>
            <Form.Item name="candidate_job_id" label="候选评测任务" rules={[{ required: true }]}>
              <InputNumber min={1} />
            </Form.Item>
            <Button type="primary" htmlType="submit" loading={create.isPending}>
              创建并评估
            </Button>
          </Form>
        </Card>
      ) : null}
      <Card title="发布评估记录" className="nv-page-section">
        {releases.isLoading ? (
          <div className="nv-page-loading">
            <Spin />
          </div>
        ) : (
        <Table
          size="middle"
          scroll={{ x: 1100 }}
          rowKey="id"
          dataSource={releases.data?.items ?? []}
          columns={[
            { title: '名称', dataIndex: 'name' },
            { title: '候选标签', dataIndex: 'candidate_label' },
            {
              title: '状态',
              dataIndex: 'status',
              render: (v: string) => <Tag>{v}</Tag>,
            },
            { title: '候选任务', dataIndex: 'candidate_job_id' },
            { title: 'Git SHA', dataIndex: 'git_commit_sha', ellipsis: true },
            { title: '门禁策略', dataIndex: 'gate_policy_version' },
            { title: '环境', dataIndex: 'candidate_environment' },
            { title: '原因', dataIndex: 'decision_reason' },
            {
              title: '操作',
              render: (_, row) =>
                admin ? (
                  <Space>
                    <Button type="link" onClick={() => evaluate.mutate(Number(row.id))}>
                      重新评估
                    </Button>
                    <Button
                      type="link"
                      onClick={() =>
                        decide.mutate({
                          id: Number(row.id),
                          decision: 'APPROVE',
                          reason: '人工确认通过',
                        })
                      }
                    >
                      批准
                    </Button>
                    <Button
                      type="link"
                      onClick={() =>
                        decide.mutate({
                          id: Number(row.id),
                          decision: 'REJECT',
                          reason: '人工拒绝发布',
                        })
                      }
                    >
                      拒绝
                    </Button>
                  </Space>
                ) : (
                  '只读'
                ),
            },
          ]}
        />
        )}
      </Card>
      <Card title="可关联的评测任务" className="nv-page-section">
        <Table
          size="middle"
          scroll={{ x: 640 }}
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
    </section>
  );
}
