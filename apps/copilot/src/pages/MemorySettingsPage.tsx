import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Alert, Button, Card, Empty, Form, Input, Modal, Select, Switch, Table, Tag, Typography, message } from 'antd';
import { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import {
  confirmMemory,
  deleteMemory,
  getMemorySettings,
  listMemories,
  listMemoryJobs,
  openMemorySource,
  patchMemory,
  patchMemoryGrant,
  patchMemorySettings,
  rejectMemory,
  shareMemory,
  type MemoryExtractionJob,
  type UserMemory,
} from '@/api/memories';
import { getCurrentIdentity } from '@/api/proposals';
import { useCopilotStore } from '@/store';

const { Text } = Typography;

const TYPE_LABEL: Record<string, string> = {
  USER_PREFERENCE: '用户偏好',
  USER_PROFILE: '用户背景',
  BUSINESS_PREFERENCE: '业务偏好',
  WORKFLOW_PREFERENCE: '工作习惯',
  USER_CONSTRAINT: '长期约束',
};

const STATUS_COLOR: Record<string, string> = {
  ACTIVE: 'green',
  CANDIDATE: 'gold',
  SUPERSEDED: 'default',
  DELETED: 'red',
};

export default function MemorySettingsPage() {
  const tenantId = useCopilotStore((s) => s.tenantId);
  const setSelectedId = useCopilotStore((s) => s.setSelectedId);
  const navigate = useNavigate();
  const query = useQueryClient();
  const [memoryType, setMemoryType] = useState<string>();
  const [status, setStatus] = useState<string>();
  const [editing, setEditing] = useState<UserMemory>();
  const [form] = Form.useForm();
  const key = ['tenant', tenantId, 'memories'];
  const identity = useQuery({
    queryKey: ['tenant', tenantId, 'copilot-current-identity'],
    queryFn: ({ signal }) => getCurrentIdentity(signal),
    enabled: tenantId != null,
  });
  const settings = useQuery({
    queryKey: [...key, 'settings'],
    queryFn: ({ signal }) => getMemorySettings(signal),
    enabled: tenantId != null,
  });
  const memories = useQuery({
    queryKey: [...key, 'list', memoryType, status],
    queryFn: ({ signal }) => listMemories(signal, { memory_type: memoryType, status, page_size: 50 }),
    enabled: tenantId != null,
  });
  const canViewJobs = Boolean(identity.data?.permissions.includes('copilot:governance:read'));
  const jobs = useQuery({
    queryKey: [...key, 'jobs'],
    queryFn: ({ signal }) => listMemoryJobs(signal),
    enabled: tenantId != null && canViewJobs,
  });
  const refresh = () => void query.invalidateQueries({ queryKey: key });
  const toggle = useMutation({
    mutationFn: (auto_extract_enabled: boolean) => patchMemorySettings({ auto_extract_enabled }),
    onSuccess: refresh,
  });
  const toggleShare = useMutation({
    mutationFn: (cross_service_share_enabled: boolean) =>
      patchMemorySettings({ cross_service_share_enabled }),
    onSuccess: refresh,
  });
  const grantKnowledge = useMutation({
    mutationFn: (enabled: boolean) => patchMemoryGrant('knowledge', enabled),
    onSuccess: () => {
      message.success('已更新 Knowledge 共享授权');
      refresh();
    },
  });
  const share = useMutation({
    mutationFn: ({ id, enabled }: { id: number; enabled: boolean }) => shareMemory(id, 'knowledge', enabled),
    onSuccess: (_data, variables) => {
      message.success(variables.enabled ? '已授权 Knowledge 读取该记忆' : '已撤销 Knowledge 读取');
      refresh();
    },
  });
  const confirm = useMutation({
    mutationFn: confirmMemory,
    onSuccess: () => {
      message.success('已确认并生效');
      refresh();
    },
  });
  const reject = useMutation({
    mutationFn: rejectMemory,
    onSuccess: () => {
      message.success('已拒绝该候选记忆');
      refresh();
    },
  });
  const remove = useMutation({
    mutationFn: deleteMemory,
    onSuccess: () => {
      message.success('已删除。关闭自动提取不会执行这一步。');
      refresh();
    },
  });
  const save = useMutation({
    mutationFn: ({ id, content }: { id: number; content: string }) => patchMemory(id, { content }),
    onSuccess: () => {
      setEditing(undefined);
      refresh();
    },
  });
  const openSource = async (row: UserMemory) => {
    const source = row.sources.find((item) => item.conversation_accessible && item.conversation_id);
    if (!source?.conversation_id) {
      message.warning('来源会话已删除或无权查看');
      return;
    }
    try {
      const result = await openMemorySource(row.id, source.conversation_id);
      setSelectedId(result.conversation_id);
      navigate(`/chat/${result.conversation_id}`);
    } catch {
      message.warning('来源会话已删除或无权查看');
    }
  };

  return (
    <div className="nv-page-body copilot-scroll">
      <section className="nv-page">
      <header className="nv-page-header">
        <div>
          <h1>记忆管理</h1>
          <p>长期偏好只属于当前租户下的你自己。关闭自动提取或跨服务共享都不会删除已有记忆。</p>
        </div>
      </header>
      <Alert
        type="info"
        showIcon
        message="自动提取、跨服务共享和删除是三件不同的事"
        description="关闭自动提取后，新对话不再创建提取任务。关闭共享后，Knowledge 等其他服务不能再读取个人共享记忆，但 Copilot 本地私有记忆仍可用。删除才会留下墓碑。"
      />
      <Card title="提取与共享" className="nv-page-section">
        <div className="nv-stack">
          <div className="nv-actions">
            <Text>自动记忆提取</Text>
            <Switch
              checked={settings.data?.auto_extract_enabled ?? true}
              loading={toggle.isPending}
              onChange={(checked) => toggle.mutate(checked)}
            />
          </div>
          <div className="nv-actions">
            <Text>跨服务共享记忆</Text>
            <Switch
              checked={settings.data?.cross_service_share_enabled ?? false}
              loading={toggleShare.isPending}
              onChange={(checked) => toggleShare.mutate(checked)}
            />
            <Button
              size="small"
              onClick={() => grantKnowledge.mutate(true)}
              loading={grantKnowledge.isPending}
            >
              授权 Knowledge
            </Button>
            <Button size="small" onClick={() => grantKnowledge.mutate(false)} loading={grantKnowledge.isPending}>
              撤销 Knowledge
            </Button>
          </div>
        </div>
      </Card>
      <Card title="筛选条件" size="small" className="nv-page-section">
      <Form layout="inline" className="nv-filter-bar">
        <Form.Item>
        <Select
          allowClear
          placeholder="记忆类型"
          style={{ width: 160 }}
          value={memoryType}
          onChange={setMemoryType}
          options={Object.entries(TYPE_LABEL).map(([value, label]) => ({ value, label }))}
        />
        </Form.Item>
        <Form.Item>
        <Select
          allowClear
          placeholder="状态"
          style={{ width: 128 }}
          value={status}
          onChange={setStatus}
          options={[
            { value: 'ACTIVE', label: '有效' },
            { value: 'CANDIDATE', label: '待确认' },
            { value: 'SUPERSEDED', label: '已替代' },
            { value: 'DELETED', label: '已删除' },
          ]}
        />
        </Form.Item>
      </Form>
      </Card>
      <Card title="记忆列表" className="nv-page-section">
      {(memories.data?.items.length ?? 0) ? (
        <Table<UserMemory>
          size="middle"
          scroll={{ x: 1400 }}
          rowKey="id"
          dataSource={memories.data?.items}
          pagination={{ pageSize: 10 }}
          columns={[
            { title: '类型', dataIndex: 'memory_type', render: (value: string) => TYPE_LABEL[value] ?? value },
            { title: 'Key', dataIndex: 'memory_key' },
            { title: '作用域', dataIndex: 'scope', render: (value: string) => value || 'SERVICE_PRIVATE' },
            { title: '来源服务', dataIndex: 'source_service', render: (value: string) => value || 'copilot' },
            {
              title: '允许的服务',
              dataIndex: 'allowed_services',
              render: (value: string[] | undefined) => (value?.length ? value.join(', ') : '-'),
            },
            { title: '内容', dataIndex: 'content' },
            {
              title: '状态',
              dataIndex: 'status',
              render: (value: string) => <Tag color={STATUS_COLOR[value]}>{value}</Tag>,
            },
            {
              title: '来源会话',
              render: (_, row) => {
                const source = row.sources.find((item) => item.conversation_id);
                if (!source?.conversation_id) return '无';
                if (!source.conversation_accessible) return '已删除或无权查看';
                return (
                  <Button type="link" size="small" onClick={() => void openSource(row)}>
                    #{source.conversation_id}
                  </Button>
                );
              },
            },
            {
              title: '确认时间',
              dataIndex: 'last_confirmed_at',
              render: (value: string | null) => (value ? value.replace('T', ' ').slice(0, 19) : '-'),
            },
            {
              title: '创建时间',
              dataIndex: 'created_at',
              render: (value: string) => value.replace('T', ' ').slice(0, 19),
            },
            {
              title: '操作',
              render: (_, row) => (
                <div className="nv-actions">
                  {row.status === 'CANDIDATE' ? (
                    <>
                      <Button size="small" type="primary" onClick={() => confirm.mutate(row.id)}>
                        确认
                      </Button>
                      <Button size="small" onClick={() => reject.mutate(row.id)}>
                        拒绝
                      </Button>
                    </>
                  ) : null}
                  {row.status === 'ACTIVE' || row.status === 'CANDIDATE' ? (
                    <>
                      <Button
                        size="small"
                        onClick={() => {
                          setEditing(row);
                          form.setFieldsValue({ content: row.content });
                        }}
                      >
                        编辑
                      </Button>
                      <Button
                        size="small"
                        onClick={() => share.mutate({ id: row.id, enabled: true })}
                      >
                        授权 Knowledge
                      </Button>
                      <Button size="small" onClick={() => share.mutate({ id: row.id, enabled: false })}>
                        撤销共享
                      </Button>
                      <Button size="small" danger onClick={() => remove.mutate(row.id)}>
                        删除
                      </Button>
                    </>
                  ) : null}
                </div>
              ),
            },
          ]}
        />
      ) : (
        <Empty description="还没有长期记忆" />
      )}
      </Card>
      {canViewJobs ? (
        <Card title="提取任务记录" className="nv-page-section">
          <Table<MemoryExtractionJob>
            size="middle"
            scroll={{ x: 960 }}
            rowKey="id"
            dataSource={jobs.data?.items ?? []}
            pagination={{ pageSize: 8 }}
            columns={[
              { title: '任务', dataIndex: 'id' },
              { title: '状态', dataIndex: 'status' },
              { title: '提取数', dataIndex: 'extracted_count' },
              { title: '跳过原因', dataIndex: 'skip_reason', render: (value: string | null) => value ?? '-' },
              { title: '耗时(ms)', dataIndex: 'model_latency_ms', render: (value: number | null) => value ?? '-' },
              { title: '失败原因', dataIndex: 'error_message', render: (value: string | null) => value ?? '-' },
              { title: '重试', dataIndex: 'retry_count' },
            ]}
          />
        </Card>
      ) : null}
      <Modal
        title="编辑记忆"
        open={Boolean(editing)}
        onCancel={() => setEditing(undefined)}
        onOk={() => form.validateFields().then((values) => save.mutate({ id: editing!.id, content: values.content }))}
        confirmLoading={save.isPending}
      >
        <Form form={form} layout="vertical" className="nv-form-stack">
          <Form.Item name="content" label="内容" rules={[{ required: true, max: 500 }]}>
            <Input.TextArea rows={4} />
          </Form.Item>
        </Form>
      </Modal>
      </section>
    </div>
  );
}
