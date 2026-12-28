import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { App, Card, Select, Table } from 'antd';
import { getAdminUsers, getTenants, setAdminRole } from '@/api/platform';

export function AdminPage() {
  const { message } = App.useApp();
  const client = useQueryClient();
  const users = useQuery({ queryKey: ['admin-users'], queryFn: () => getAdminUsers() });
  const tenants = useQuery({ queryKey: ['admin-tenants'], queryFn: getTenants });
  const mutate = useMutation({
    mutationFn: ({ id, role }: { id: number; role: string }) => setAdminRole(id, role),
    onSuccess: () => {
      message.success('已更新平台角色');
      void client.invalidateQueries({ queryKey: ['admin-users'] });
    },
    onError: (error: Error) => message.error(error.message),
  });
  return (
    <section className="nv-page">
      <header className="nv-page-header">
        <div>
          <h1>平台管理</h1>
          <p>管理平台角色与授权租户，不改变 IAM 租户内权限模型。</p>
        </div>
      </header>
      <Card title="平台权限" className="nv-page-section">
        <Table
          size="middle"
          scroll={{ x: 720 }}
          rowKey="id"
          loading={users.isLoading}
          dataSource={users.data ?? []}
          columns={[
            { title: '邮箱', dataIndex: 'email' },
            { title: '名称', dataIndex: 'display_name' },
            { title: '状态', dataIndex: 'status' },
            {
              title: '平台角色',
              render: (_, row) => (
                <Select
                  value={row.platform_role}
                  style={{ width: 140 }}
                  options={[
                    { value: 'NONE', label: 'NONE' },
                    { value: 'VIEWER', label: 'VIEWER' },
                    { value: 'ADMIN', label: 'ADMIN' },
                  ]}
                  onChange={(role) => mutate.mutate({ id: row.id, role })}
                />
              ),
            },
          ]}
        />
      </Card>
      <Card title="租户查看" className="nv-page-section">
        <Table
          size="middle"
          scroll={{ x: 640 }}
          rowKey="id"
          loading={tenants.isLoading}
          dataSource={tenants.data ?? []}
          columns={[
            { title: 'ID', dataIndex: 'id' },
            { title: '名称', dataIndex: 'name' },
            { title: '编码', dataIndex: 'code' },
            { title: '状态', dataIndex: 'status' },
          ]}
        />
      </Card>
    </section>
  );
}
