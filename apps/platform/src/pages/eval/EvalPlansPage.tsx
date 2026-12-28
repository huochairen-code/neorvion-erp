import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Alert, App, Button, Card, Form, Input, InputNumber, Select, Space, Spin, Table, Tag } from 'antd';
import {
  createEvalPlan,
  getEvalPlans,
  getEvalTargets,
  getMe,
  pauseEvalPlan,
  resumeEvalPlan,
  triggerEvalPlan,
} from '@/api/platform';
import { useFilterStore } from '@/stores/filter-store';

export function EvalPlansPage() {
  const { message } = App.useApp();
  const client = useQueryClient();
  const tenantId = useFilterStore((s) => s.tenantId);
  const me = useQuery({ queryKey: ['platform-me'], queryFn: getMe });
  const targets = useQuery({ queryKey: ['eval-targets', tenantId], queryFn: getEvalTargets });
  const plans = useQuery({ queryKey: ['eval-plans', tenantId], queryFn: getEvalPlans });
  const create = useMutation({
    mutationFn: createEvalPlan,
    onSuccess: () => {
      message.success('已创建计划');
      void client.invalidateQueries({ queryKey: ['eval-plans'] });
    },
    onError: (error: Error) => message.error(error.message),
  });
  const act = useMutation({
    mutationFn: async ({ id, action }: { id: number; action: 'pause' | 'resume' | 'trigger' }) => {
      if (action === 'pause') return pauseEvalPlan(id);
      if (action === 'resume') return resumeEvalPlan(id);
      return triggerEvalPlan(id, { trigger_kind: 'MANUAL' });
    },
    onSuccess: () => {
      message.success('已更新');
      void client.invalidateQueries({ queryKey: ['eval-plans'] });
    },
    onError: (error: Error) => message.error(error.message),
  });
  const admin = me.data?.platform_role === 'ADMIN';
  return (
    <section className="nv-page">
      <header className="nv-page-header">
        <div>
          <h1>持续评测计划</h1>
          <p>按间隔或版本事件触发评测。默认 REPLAY，不会擅自改成 LIVE。</p>
        </div>
      </header>
      {plans.error ? <Alert type="error" showIcon title={(plans.error as Error).message} /> : null}
      {admin ? (
        <Card title="创建持续评测计划" className="nv-page-section">
          <Form
            layout="vertical"
            className="nv-form-stack"
            onFinish={(values) =>
              create.mutate({
                name: values.name,
                target_id: values.target_id,
                trigger_kind: values.trigger_kind,
                interval_minutes: values.interval_minutes,
                token_budget: values.token_budget,
                max_concurrency: 1,
                execution_kind: 'REPLAY',
              })
            }
          >
            <Form.Item name="name" label="计划名称" rules={[{ required: true }]}>
              <Input />
            </Form.Item>
            <Form.Item name="target_id" label="评测对象" rules={[{ required: true }]}>
              <Select
                options={(targets.data ?? []).map((item) => ({
                  value: item.id,
                  label: `${item.display_name} (${item.source_service})`,
                }))}
              />
            </Form.Item>
            <Form.Item name="trigger_kind" label="触发方式" initialValue="INTERVAL">
              <Select
                options={[
                  { value: 'MANUAL', label: '手动' },
                  { value: 'INTERVAL', label: '定时' },
                  { value: 'VERSION_CHANGE', label: '显式版本事件' },
                  { value: 'CANDIDATE', label: '受控候选' },
                  { value: 'COMMIT', label: 'Git Commit' },
                  { value: 'PROMPT_CHANGE', label: 'Prompt 变更' },
                  { value: 'MODEL_CHANGE', label: '模型变更' },
                  { value: 'RAG_CHANGE', label: 'RAG 策略变更' },
                ]}
              />
            </Form.Item>
            <Form.Item name="interval_minutes" label="间隔分钟" initialValue={1440}>
              <InputNumber min={5} />
            </Form.Item>
            <Form.Item name="token_budget" label="任务 Token 预算（可选）">
              <InputNumber min={1} />
            </Form.Item>
            <Button type="primary" htmlType="submit" loading={create.isPending}>
              创建计划
            </Button>
          </Form>
        </Card>
      ) : null}
      <Card title="持续评测计划" className="nv-page-section">
        {plans.isLoading ? (
          <div className="nv-page-loading">
            <Spin />
          </div>
        ) : (plans.data ?? []).length === 0 ? (
          <p>还没有评测计划</p>
        ) : (
          <Table
            size="middle"
            scroll={{ x: 860 }}
            rowKey="id"
            dataSource={plans.data ?? []}
            columns={[
              { title: '名称', dataIndex: 'name' },
              { title: '触发', dataIndex: 'trigger_kind' },
              {
                title: '状态',
                render: (_, row) => (
                  <Space>
                    <Tag color={row.enabled ? 'green' : 'default'}>{row.enabled ? '启用' : '停用'}</Tag>
                    {row.paused ? <Tag>已暂停</Tag> : null}
                  </Space>
                ),
              },
              { title: '下次运行', dataIndex: 'next_run_at', render: (v: string | null) => v || '-' },
              {
                title: '操作',
                render: (_, row) =>
                  admin ? (
                    <Space>
                      <Button type="link" onClick={() => act.mutate({ id: row.id, action: 'trigger' })}>
                        立即执行
                      </Button>
                      {row.paused ? (
                        <Button type="link" onClick={() => act.mutate({ id: row.id, action: 'resume' })}>
                          恢复
                        </Button>
                      ) : (
                        <Button type="link" onClick={() => act.mutate({ id: row.id, action: 'pause' })}>
                          暂停
                        </Button>
                      )}
                    </Space>
                  ) : (
                    '只读'
                  ),
              },
            ]}
          />
        )}
      </Card>
    </section>
  );
}
