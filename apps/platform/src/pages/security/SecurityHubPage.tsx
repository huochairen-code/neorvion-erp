import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { App, Button, Card, Descriptions, Input, Select, Space, Spin, Switch, Table, Tag } from 'antd';
import { useState } from 'react';
import { useNavigate, useParams } from 'react-router-dom';
import {
  createSecurityEvalCase,
  getAlerts,
  getAuditLogs,
  getMe,
  getRiskRules,
  getSecurityEvent,
  getSecurityEvents,
  getSecurityOverview,
  handleSecurityEvent,
  patchRiskRule,
  scanSecurity,
} from '@/api/platform';
import { useFilterStore } from '@/stores/filter-store';

export function SecurityOverviewPage() {
  const tenantId = useFilterStore((s) => s.tenantId);
  const { message } = App.useApp();
  const client = useQueryClient();
  const me = useQuery({ queryKey: ['platform-me'], queryFn: getMe });
  const query = useQuery({ queryKey: ['sec-overview', tenantId], queryFn: getSecurityOverview });
  const scan = useMutation({
    mutationFn: scanSecurity,
    onSuccess: (data) => {
      message.success(`扫描完成，新建 ${data.created} 条`);
      void client.invalidateQueries({ queryKey: ['sec-overview'] });
    },
    onError: (error: Error) => message.error(error.message),
  });
  if (query.isLoading) return <Spin />;
  const events = (query.data?.recent_events as Array<Record<string, string>>) ?? [];
  return (
    <Card
      title="安全概览"
      extra={
        me.data?.platform_role === 'ADMIN' ? (
          <Button type="primary" loading={scan.isPending} onClick={() => scan.mutate()}>
            扫描源事件
          </Button>
        ) : null
      }
    >
      <p>
        事件 {String(query.data?.event_count ?? 0)}，已实现规则 {String(query.data?.implemented_rules ?? 0)}，
        预留 {String(query.data?.reserved_rules ?? 0)}
      </p>
      <Table
        rowKey="id"
        dataSource={events}
        columns={[
          { title: '类型', dataIndex: 'risk_type' },
          { title: '等级', dataIndex: 'severity' },
          { title: '状态', dataIndex: 'status' },
          { title: '时间', dataIndex: 'occurred_at' },
        ]}
      />
    </Card>
  );
}

export function SecurityEventsPage() {
  const tenantId = useFilterStore((s) => s.tenantId);
  const navigate = useNavigate();
  const [status, setStatus] = useState<string | undefined>();
  const query = useQuery({
    queryKey: ['sec-events', tenantId, status],
    queryFn: () => getSecurityEvents(1, status ? { status } : undefined),
  });
  return (
    <Card
      title="安全事件"
      extra={
        <Select
          allowClear
          placeholder="状态"
          style={{ width: 160 }}
          value={status}
          onChange={setStatus}
          options={['OPEN', 'IN_PROGRESS', 'RESOLVED', 'FALSE_POSITIVE'].map((v) => ({ value: v, label: v }))}
        />
      }
    >
      <Table
        rowKey="id"
        loading={query.isLoading}
        dataSource={query.data?.items ?? []}
        onRow={(row) => ({ onClick: () => navigate(`/security/events/${row.id}`) })}
        columns={[
          { title: 'ID', dataIndex: 'id' },
          { title: '风险', dataIndex: 'risk_type' },
          { title: '等级', dataIndex: 'severity', render: (v: string) => <Tag color="red">{v}</Tag> },
          { title: '状态', dataIndex: 'status' },
          { title: '租户', dataIndex: 'tenant_id' },
          { title: '依据', dataIndex: 'detection_basis' },
          { title: '时间', dataIndex: 'occurred_at' },
        ]}
      />
    </Card>
  );
}

export function SecurityEventDetailPage() {
  const { id } = useParams();
  const navigate = useNavigate();
  const { message } = App.useApp();
  const client = useQueryClient();
  const tenantId = useFilterStore((s) => s.tenantId);
  const me = useQuery({ queryKey: ['platform-me'], queryFn: getMe });
  const [comment, setComment] = useState('');
  const query = useQuery({
    queryKey: ['sec-event', id, tenantId],
    queryFn: () => getSecurityEvent(Number(id)),
  });
  const handle = useMutation({
    mutationFn: (action: string) => handleSecurityEvent(Number(id), action, comment),
    onSuccess: () => {
      message.success('已记录处置');
      void client.invalidateQueries({ queryKey: ['sec-event', id] });
    },
    onError: (error: Error) => message.error(error.message),
  });
  const evalCase = useMutation({
    mutationFn: () => createSecurityEvalCase(Number(id)),
    onSuccess: () => {
      message.success('已创建安全评测候选，关闭风险不等于安全评测通过');
      void client.invalidateQueries({ queryKey: ['regression'] });
    },
    onError: (error: Error) => message.error(error.message),
  });
  if (query.isLoading) return <Spin />;
  const detail = query.data as unknown as {
    event?: Record<string, unknown>;
    actions?: Array<Record<string, unknown>>;
    alerts?: Array<Record<string, unknown>>;
  };
  const row = (detail?.event ?? query.data) as
    | {
        id?: number;
        risk_type?: string;
        status?: string;
        run_id?: string;
        trace_id?: string;
        tenant_id?: number;
        detection_basis?: string;
        payload?: unknown;
        source_service?: string;
        occurrence_count?: number;
      }
    | undefined;
  return (
    <Card title={`安全事件 #${row?.id}`}>
      <Descriptions column={2}>
        <Descriptions.Item label="风险">{row?.risk_type}</Descriptions.Item>
        <Descriptions.Item label="状态">{row?.status}</Descriptions.Item>
        <Descriptions.Item label="服务">{row?.source_service || '-'}</Descriptions.Item>
        <Descriptions.Item label="次数">{row?.occurrence_count ?? 1}</Descriptions.Item>
        <Descriptions.Item label="Run">{row?.run_id || '-'}</Descriptions.Item>
        <Descriptions.Item label="Trace">
          {row?.trace_id && row.source_service && row.tenant_id ? (
            <a
              onClick={() =>
                navigate(
                  `/data/traces/${row.source_service}/${row.tenant_id}/${encodeURIComponent(String(row.trace_id))}`,
                )
              }
            >
              {row.trace_id}
            </a>
          ) : (
            row?.trace_id || '-'
          )}
        </Descriptions.Item>
        <Descriptions.Item label="依据" span={2}>
          {row?.detection_basis}
        </Descriptions.Item>
      </Descriptions>
      <pre className="mt-3 text-xs">{JSON.stringify(row?.payload, null, 2)}</pre>
      <Table
        className="mt-4"
        rowKey="id"
        pagination={false}
        dataSource={detail?.actions ?? []}
        columns={[
          { title: '处置', dataIndex: 'action' },
          { title: '操作者', dataIndex: 'actor_user_id' },
          { title: '说明', dataIndex: 'comment' },
          { title: '时间', dataIndex: 'created_at' },
        ]}
      />
      {me.data?.platform_role === 'ADMIN' ? (
        <Space className="mt-4" direction="vertical" style={{ width: '100%' }}>
          <Input.TextArea value={comment} onChange={(e) => setComment(e.target.value)} placeholder="处置说明" />
          <Space>
            <Button onClick={() => handle.mutate('IN_PROGRESS')}>处理中</Button>
            <Button type="primary" onClick={() => handle.mutate('RESOLVE')}>
              已解决
            </Button>
            <Button onClick={() => handle.mutate('FALSE_POSITIVE')}>误报</Button>
            <Button loading={evalCase.isPending} onClick={() => evalCase.mutate()}>
              创建安全评测案例
            </Button>
          </Space>
        </Space>
      ) : null}
    </Card>
  );
}

export function RiskRulesPage() {
  const { message } = App.useApp();
  const client = useQueryClient();
  const me = useQuery({ queryKey: ['platform-me'], queryFn: getMe });
  const query = useQuery({ queryKey: ['risk-rules'], queryFn: getRiskRules });
  const patch = useMutation({
    mutationFn: ({ id, enabled }: { id: number; enabled: boolean }) => patchRiskRule(id, { enabled }),
    onSuccess: () => {
      message.success('已更新规则');
      void client.invalidateQueries({ queryKey: ['risk-rules'] });
    },
    onError: (error: Error) => message.error(error.message),
  });
  return (
    <Card title="风险规则">
      <Table
        rowKey="id"
        loading={query.isLoading}
        dataSource={query.data ?? []}
        columns={[
          { title: '编码', dataIndex: 'code' },
          { title: '名称', dataIndex: 'name' },
          {
            title: '实现状态',
            dataIndex: 'detection_status',
            render: (v: string) => <Tag color={v === 'IMPLEMENTED' ? 'green' : 'default'}>{v}</Tag>,
          },
          { title: '等级', dataIndex: 'severity' },
          { title: '最近执行', dataIndex: 'last_run_status', render: (v: string | null) => v || '-' },
          { title: '说明', dataIndex: 'description' },
          {
            title: '启用',
            render: (_, row) => (
              <Switch
                checked={row.enabled}
                disabled={row.detection_status === 'RESERVED' || me.data?.platform_role !== 'ADMIN'}
                onChange={(enabled) => patch.mutate({ id: row.id, enabled })}
              />
            ),
          },
        ]}
      />
    </Card>
  );
}

export function AlertsPage() {
  const tenantId = useFilterStore((s) => s.tenantId);
  const query = useQuery({ queryKey: ['alerts', tenantId], queryFn: () => getAlerts() });
  return (
    <Card title="告警记录">
      <Table
        rowKey="id"
        loading={query.isLoading}
        dataSource={query.data?.items ?? []}
        columns={[
          { title: '规则', dataIndex: 'rule_code' },
          { title: '标题', dataIndex: 'title' },
          { title: '等级', dataIndex: 'severity' },
          { title: '状态', dataIndex: 'status' },
          { title: '租户', dataIndex: 'tenant_id' },
          { title: '内容', dataIndex: 'message' },
          { title: '时间', dataIndex: 'created_at' },
        ]}
      />
    </Card>
  );
}

export function AuditPage() {
  const query = useQuery({ queryKey: ['audit'], queryFn: () => getAuditLogs() });
  return (
    <Card title="审计记录">
      <Table
        rowKey="id"
        loading={query.isLoading}
        dataSource={query.data?.items ?? []}
        columns={[
          { title: '时间', dataIndex: 'created_at' },
          { title: '操作者', dataIndex: 'actor_user_id' },
          { title: '动作', dataIndex: 'action' },
          { title: '对象', dataIndex: 'target_type' },
          { title: '对象 ID', dataIndex: 'target_id' },
        ]}
      />
    </Card>
  );
}
