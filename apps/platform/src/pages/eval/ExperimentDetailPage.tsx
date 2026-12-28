import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Alert, App, Button, Card, Descriptions, Drawer, Progress, Spin, Table, Tag } from 'antd';
import { useState } from 'react';
import { useNavigate, useParams } from 'react-router-dom';
import {
  cancelExperiment,
  cloneExperiment,
  compareExperiment,
  getExperiment,
  getExperimentCase,
  getMe,
  startExperiment,
  type ExperimentRunRow,
  type ExperimentVariant,
} from '@/api/platform';
import { useFilterStore } from '@/stores/filter-store';

function statusColor(status?: string) {
  if (status === 'SUCCESS' || status === 'PASSED') return 'green';
  if (status === 'PARTIAL') return 'gold';
  if (status === 'FAILED' || status === 'FAIL' || status === 'CANCELLED') return 'red';
  if (status === 'RUNNING' || status === 'QUEUED') return 'blue';
  return 'default';
}

function rateText(value: unknown) {
  if (typeof value !== 'number') return '-';
  return `${Math.round(value * 100)}%`;
}

export function ExperimentDetailPage() {
  const { id } = useParams();
  const experimentId = Number(id);
  const { message } = App.useApp();
  const client = useQueryClient();
  const navigate = useNavigate();
  const tenantId = useFilterStore((s) => s.tenantId);
  const [caseKey, setCaseKey] = useState<string>();
  const me = useQuery({ queryKey: ['platform-me'], queryFn: getMe });
  const query = useQuery({
    queryKey: ['experiment', experimentId, tenantId],
    queryFn: () => getExperiment(experimentId),
    refetchInterval: 4000,
  });
  const compare = useQuery({
    queryKey: ['experiment-compare', experimentId, tenantId, query.data?.status],
    queryFn: () => compareExperiment(experimentId),
    enabled: ['SUCCESS', 'PARTIAL', 'FAILED'].includes(String(query.data?.status || '')),
  });
  const caseQuery = useQuery({
    queryKey: ['experiment-case', experimentId, caseKey],
    queryFn: () => getExperimentCase(experimentId, caseKey!),
    enabled: Boolean(caseKey),
  });
  const start = useMutation({
    mutationFn: () => startExperiment(experimentId),
    onSuccess: (row) => {
      message.success(row.combo_warning ? '已启动。组合变量结果不能单因子归因。配置已冻结。' : '已启动，配置已冻结');
      void client.invalidateQueries({ queryKey: ['experiment', experimentId] });
    },
    onError: (error: Error) => message.error(error.message),
  });
  const cancel = useMutation({
    mutationFn: () => cancelExperiment(experimentId),
    onSuccess: () => {
      message.success('已取消实验');
      void client.invalidateQueries({ queryKey: ['experiment', experimentId] });
    },
    onError: (error: Error) => message.error(error.message),
  });
  const clone = useMutation({
    mutationFn: () => cloneExperiment(experimentId),
    onSuccess: (row) => navigate(`/eval/experiments/${row.id}`),
    onError: (error: Error) => message.error(error.message),
  });
  const row = query.data;
  const admin = me.data?.platform_role === 'ADMIN';
  const variants = row?.variants ?? [];
  const runs = row?.runs ?? [];
  const items = ((compare.data?.items as Array<Record<string, unknown>>) ?? []) as Array<Record<string, unknown>>;
  const caseDiff = (items[0]?.case_diff as Record<string, string[]> | undefined) || {};
  return (
    <section className="nv-page">
      <header className="nv-page-header">
        <div>
          <h1>{row ? `实验 #${row.id} ${row.name}` : `实验 #${experimentId}`}</h1>
          <p>同一数据集、同一评分规则下比较 Baseline 与 Variant。大模型实验不能保证完全确定性复现。</p>
        </div>
      </header>
      {query.error ? (
        <Alert type="error" showIcon title={(query.error as Error).message} />
      ) : query.isLoading ? (
        <Card className="nv-page-section">
          <div className="nv-page-loading">
            <Spin />
          </div>
        </Card>
      ) : !row ? (
        <Card className="nv-page-section">实验不存在</Card>
      ) : (
        <>
      {row.combo_warning ? (
        <Alert type="warning" showIcon message={row.combo_warning_text || '组合变量实验无法直接证明某一项配置独立产生了改善。'} />
      ) : (
        <Alert type="info" showIcon message="同一数据集、同一评分规则下比较 Baseline 与 Variant。大模型实验不能保证完全确定性复现。" />
      )}
      {(row.comparability_notes ?? []).length ? (
        <Alert type="warning" showIcon message={(row.comparability_notes ?? []).join(' ')} />
      ) : null}
      <Card
        title="实验摘要"
        className="nv-page-section"
        extra={
          <div className="nv-actions">
            {admin && row.status === 'DRAFT' ? (
              <Button type="primary" loading={start.isPending} onClick={() => start.mutate()}>
                确认预算并启动
              </Button>
            ) : null}
            {admin && ['RUNNING', 'DRAFT'].includes(row.status) ? (
              <Button danger loading={cancel.isPending} onClick={() => cancel.mutate()}>
                取消
              </Button>
            ) : null}
            {admin ? (
              <Button loading={clone.isPending} onClick={() => clone.mutate()}>
                按配置创建新实验
              </Button>
            ) : null}
          </div>
        }
      >
        <Descriptions column={2}>
          <Descriptions.Item label="状态">
            <Tag color={statusColor(row.status)}>{row.status}</Tag>
          </Descriptions.Item>
          <Descriptions.Item label="类型">{row.experiment_kind}</Descriptions.Item>
          <Descriptions.Item label="系统">{row.source_service}</Descriptions.Item>
          <Descriptions.Item label="模式">{row.execution_kind} / {row.coverage_scope}</Descriptions.Item>
          <Descriptions.Item label="数据集">
            {row.source_dataset_id} / v{row.source_dataset_version ?? '-'}
          </Descriptions.Item>
          <Descriptions.Item label="配置哈希">{row.config_hash || '未冻结'}</Descriptions.Item>
          <Descriptions.Item label="目的" span={2}>
            {row.purpose || '-'}
          </Descriptions.Item>
          <Descriptions.Item label="假设" span={2}>
            {row.hypothesis || '-'}
          </Descriptions.Item>
          <Descriptions.Item label="进度" span={2}>
            <Progress percent={row.progress?.percent ?? 0} />
            成功 {row.progress?.success ?? 0} / 失败 {row.progress?.failed ?? 0} / 总计 {row.progress?.total ?? 0}
          </Descriptions.Item>
          <Descriptions.Item label="错误" span={2}>
            {row.error_message || '-'}
          </Descriptions.Item>
        </Descriptions>
        <p className="mt-2 text-xs text-[color:var(--nv-text-secondary)]">
          安全硬失败不允许被高分抵消。效果更好也不能自动发布模型或替换生产 Prompt。
        </p>
      </Card>
      <Card title="方案" className="nv-page-section">
        <Table
          size="middle"
          scroll={{ x: 720 }}
          rowKey="id"
          dataSource={variants}
          pagination={false}
          columns={[
            { title: '角色', dataIndex: 'role', render: (v: string) => <Tag>{v}</Tag> },
            { title: '名称', dataIndex: 'name' },
            {
              title: '模型',
              render: (_: unknown, item: ExperimentVariant) => String(item.model?.model || item.model?.provider || '-'),
            },
            {
              title: 'RAG',
              render: (_: unknown, item: ExperimentVariant) =>
                item.rag?.strategy ? `${item.rag.strategy} / k=${String(item.rag.top_k ?? '-')}` : '-',
            },
            { title: '哈希', dataIndex: 'config_hash', render: (v: string | null) => v?.slice(0, 12) || '-' },
          ]}
        />
      </Card>
      <Card title="运行" className="nv-page-section">
        <Table
          size="middle"
          scroll={{ x: 960 }}
          rowKey="id"
          dataSource={runs}
          columns={[
            { title: '方案', dataIndex: 'variant_id' },
            { title: '重复', dataIndex: 'repeat_index' },
            { title: '评测任务', dataIndex: 'eval_job_id', render: (v: number | null) => (v ? `#${v}` : '-') },
            {
              title: '状态',
              dataIndex: 'status',
              render: (v: string) => <Tag color={statusColor(v)}>{v}</Tag>,
            },
            {
              title: '配置核对',
              render: (_: unknown, item: ExperimentRunRow) =>
                item.config_match == null ? (
                  '-'
                ) : (
                  <Tag color={item.config_match ? 'green' : 'orange'}>
                    {item.config_match ? '预期=实际' : item.mismatch_reason || '不一致'}
                  </Tag>
                ),
            },
            { title: '错误', dataIndex: 'error_message', render: (v: string | null) => v || '-' },
            {
              title: '任务',
              render: (_: unknown, item: ExperimentRunRow) =>
                item.eval_job_id ? (
                  <Button type="link" onClick={() => navigate(`/eval/jobs/${item.eval_job_id}`)}>
                    打开评测
                  </Button>
                ) : (
                  '-'
                ),
            },
          ]}
        />
      </Card>
      <Card title="方案对比" className="nv-page-section">
        {compare.isLoading ? (
          <div className="nv-page-loading">
            <Spin />
          </div>
        ) : (
        <Table
          size="middle"
          scroll={{ x: 860 }}
          rowKey={(item) => String(item.variant_id)}
          dataSource={items}
          columns={[
            { title: 'Variant', dataIndex: 'variant_name' },
            {
              title: '可比较',
              dataIndex: 'comparable',
              render: (v: boolean | undefined, item) =>
                item.status === 'MISSING' ? (
                  <Tag>缺失</Tag>
                ) : (
                  <Tag color={v ? 'green' : 'orange'}>{v ? '可比较' : '不可直接比较'}</Tag>
                ),
            },
            {
              title: '通过率',
              render: (_: unknown, item) => {
                const pass = ((item.summary as Record<string, unknown>) || {}).pass_rate as Record<string, unknown> | undefined;
                return `${rateText(pass?.baseline)} → ${rateText(pass?.candidate)}`;
              },
            },
            {
              title: '修复 / 回归',
              render: (_: unknown, item) => {
                const summary = (item.summary as Record<string, number>) || {};
                return `修复 ${summary.fixed ?? 0}，新增回归 ${summary.new_failures ?? 0}`;
              },
            },
            { title: '原因', dataIndex: 'incompatibility_reason', render: (v: string | null) => v || '-' },
          ]}
        />
        )}
        <p className="mt-2 text-xs text-[color:var(--nv-text-secondary)]">
          对比耗时和成本时需考虑测量环境差异，避免过度结论。
        </p>
      </Card>
      <Card title="样本差异" className="nv-page-section">
        <div className="nv-toolbar" style={{ marginBottom: 16 }}>
          {(['fixed', 'new_failures', 'still_failing', 'still_passing'] as const).map((key) => (
            <span key={key}>
              {key}：{(caseDiff[key] || []).length}
            </span>
          ))}
        </div>
        <Table
          size="middle"
          scroll={{ x: 640 }}
          rowKey="key"
          dataSource={[
            ...((caseDiff.fixed || []).map((key) => ({ key, kind: '修复' })) as Array<{ key: string; kind: string }>),
            ...((caseDiff.new_failures || []).map((key) => ({ key, kind: '新增回归' })) as Array<{ key: string; kind: string }>),
            ...((caseDiff.still_failing || []).map((key) => ({ key, kind: '持续失败' })) as Array<{ key: string; kind: string }>),
          ]}
          columns={[
            { title: 'Case Key', dataIndex: 'key' },
            { title: '变化', dataIndex: 'kind' },
            {
              title: '详情',
              render: (_: unknown, item: { key: string }) => (
                <Button type="link" onClick={() => setCaseKey(item.key)}>
                  查看
                </Button>
              ),
            },
          ]}
        />
      </Card>
      <Drawer title={`样本 ${caseKey}`} open={Boolean(caseKey)} width={720} onClose={() => setCaseKey(undefined)}>
        <div className="nv-dialog-stack">
        {caseQuery.isLoading ? <Spin /> : null}
        {caseQuery.data ? (
          <div className="nv-stack">
            <p>覆盖率 {String(caseQuery.data.coverage)}</p>
            <p className="text-xs">{String(caseQuery.data.hard_fail_note || '')}</p>
            {((caseQuery.data.sides as Array<Record<string, unknown>>) || []).map((side) => (
              <Card key={String(side.variant_id)} size="small" title={`${side.role} ${side.variant_name}`}>
                {side.missing ? (
                  <Tag>该方案缺少此样本，不可比较</Tag>
                ) : (
                  <>
                    <p>
                      状态 <Tag color={statusColor(String(side.status))}>{String(side.status)}</Tag>
                      {side.hard_failed ? <Tag color="red">安全硬失败</Tag> : null}
                    </p>
                    <p>回答：{String(((side.actual as Record<string, unknown>) || {}).answer || '-')}</p>
                    <p>失败原因：{String(side.failure_reason || '-')}</p>
                    {side.trace_id ? (
                      <Button type="link" onClick={() => navigate(`/eval/jobs/${String(side.job_id)}`)}>
                        打开评测任务 / Trace
                      </Button>
                    ) : null}
                  </>
                )}
              </Card>
            ))}
          </div>
        ) : null}
        </div>
      </Drawer>
        </>
      )}
    </section>
  );
}
