import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Alert, App, Button, Card, Progress, Space, Spin, Table, Tag } from 'antd';
import { useNavigate } from 'react-router-dom';
import { cloneExperiment, getExperiments, getMe, type Experiment } from '@/api/platform';
import { useFilterStore } from '@/stores/filter-store';

function statusColor(status?: string) {
  if (status === 'SUCCESS') return 'green';
  if (status === 'PARTIAL') return 'gold';
  if (status === 'FAILED' || status === 'CANCELLED') return 'red';
  if (status === 'RUNNING') return 'blue';
  return 'default';
}

export function ExperimentsPage() {
  const { message } = App.useApp();
  const client = useQueryClient();
  const navigate = useNavigate();
  const tenantId = useFilterStore((s) => s.tenantId);
  const me = useQuery({ queryKey: ['platform-me'], queryFn: getMe });
  const query = useQuery({ queryKey: ['experiments', tenantId], queryFn: () => getExperiments() });
  const clone = useMutation({
    mutationFn: cloneExperiment,
    onSuccess: (row) => {
      message.success('已根据历史配置创建新实验');
      navigate(`/eval/experiments/${row.id}`);
    },
    onError: (error: Error) => message.error(error.message),
  });
  const admin = me.data?.platform_role === 'ADMIN';
  return (
    <section className="nv-page">
      <header className="nv-page-header">
        <div>
          <h1>实验管理</h1>
          <p>编排 Baseline 与 Variant，真正执行仍走评测引擎。LIVE 才会调用新模型或新 Prompt。</p>
        </div>
        {admin ? (
          <div className="nv-actions">
            <Button type="primary" onClick={() => navigate('/eval/experiments/new')}>
              创建实验
            </Button>
          </div>
        ) : null}
      </header>
      <Alert
        type="info"
        showIcon
        message="历史重评不能证明新配置生效。组合变量实验结果无法直接单因子归因。"
      />
      <Card title="实验列表" className="nv-page-section">
        {query.error ? (
          <Alert type="error" showIcon title={(query.error as Error).message} />
        ) : query.isLoading ? (
          <div className="nv-page-loading">
            <Spin />
          </div>
        ) : (
        <Table
          size="middle"
          scroll={{ x: 1100 }}
          rowKey="id"
          dataSource={query.data?.items ?? []}
          onRow={(row) => ({ onClick: () => navigate(`/eval/experiments/${row.id}`) })}
          columns={[
            { title: 'ID', dataIndex: 'id', width: 70 },
            { title: '名称', dataIndex: 'name' },
            { title: '类型', dataIndex: 'experiment_kind' },
            { title: '系统', dataIndex: 'source_service' },
            { title: '模式', dataIndex: 'execution_kind' },
            {
              title: '状态',
              dataIndex: 'status',
              render: (v: string) => <Tag color={statusColor(v)}>{v}</Tag>,
            },
            {
              title: '进度',
              render: (_: unknown, row: Experiment) =>
                row.progress ? (
                  <Progress percent={row.progress.percent} size="small" status={row.status === 'FAILED' ? 'exception' : 'normal'} />
                ) : (
                  '-'
                ),
            },
            {
              title: '组合变量',
              dataIndex: 'combo_warning',
              render: (v: boolean) => (v ? <Tag color="orange">不可单因子归因</Tag> : '-'),
            },
            {
              title: '操作',
              render: (_: unknown, row: Experiment) =>
                admin ? (
                  <Space>
                    <Button
                      type="link"
                      onClick={(event) => {
                        event.stopPropagation();
                        clone.mutate(row.id);
                      }}
                    >
                      按配置复现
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
    </section>
  );
}
