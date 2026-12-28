import { ThemeSettingsTrigger } from '@neorvion/theme';
import { LogoutOutlined } from '@ant-design/icons';
import { Button, Layout, Menu, Select, Space, Tag, type MenuProps } from 'antd';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { Outlet, useLocation, useNavigate } from 'react-router-dom';
import { getMe, getTenants } from '@/api/platform';
import { logoutAccount } from '@/api/auth';
import { expireSession } from '@/api/client';
import { useFilterStore } from '@/stores/filter-store';

const { Header, Sider, Content } = Layout;

function menuItems(isAdmin: boolean): MenuProps['items'] {
  const items: MenuProps['items'] = [
    { key: '/', label: '平台概览' },
    {
      key: 'data',
      label: '数据中台',
      children: [
        { key: '/data', label: '数据概览' },
        { key: '/data/sources', label: '数据源管理' },
        { key: '/data/sync', label: '同步记录' },
        { key: '/data/runtime', label: 'AI 运行记录' },
        { key: '/data/performance', label: '性能分析' },
        { key: '/data/governance', label: 'AI 数据治理' },
        { key: '/data/governance/feedbacks', label: '用户反馈' },
        { key: '/data/governance/samples', label: '样本工作台' },
      ],
    },
    {
      key: 'eval',
      label: '评测中台',
      children: [
        { key: '/eval', label: '评测概览' },
        { key: '/eval/optimization', label: '持续优化' },
        { key: '/eval/targets', label: '对象与任务' },
        { key: '/eval/experiments', label: '实验管理' },
        { key: '/eval/plans', label: '持续评测计划' },
        { key: '/eval/compare', label: '版本对比' },
        { key: '/eval/regression', label: '回归案例' },
        { key: '/eval/gates', label: '质量门禁' },
        { key: '/eval/releases', label: '发布评估' },
      ],
    },
    {
      key: 'security',
      label: '安全风控',
      children: [
        { key: '/security', label: '安全概览' },
        { key: '/security/events', label: '风险事件' },
        { key: '/security/rules', label: '风险规则' },
        { key: '/security/alerts', label: '告警记录' },
        { key: '/security/audit', label: '审计记录' },
      ],
    },
    { key: '/reports', label: '治理报告' },
  ];
  if (isAdmin) items.push({ key: '/admin', label: '平台管理' });
  return items;
}

export function PlatformLayout() {
  const navigate = useNavigate();
  const location = useLocation();
  const tenantId = useFilterStore((s) => s.tenantId);
  const setTenantId = useFilterStore((s) => s.setTenantId);
  const client = useQueryClient();
  const me = useQuery({ queryKey: ['platform-me'], queryFn: getMe });
  const tenants = useQuery({ queryKey: ['platform-tenants'], queryFn: getTenants });

  return (
    <Layout className="h-full">
      <Sider width={220} className="border-r border-[color:var(--nv-border)]">
        <div className="px-4 py-5 text-sm font-semibold" style={{ color: 'var(--nv-text-header)' }}>
          Neorvion Platform
        </div>
        <Menu
          mode="inline"
          selectedKeys={[location.pathname]}
          defaultOpenKeys={['data', 'eval', 'security']}
          items={menuItems(me.data?.platform_role === 'ADMIN')}
          onClick={({ key }) => {
            if (key.startsWith('/')) navigate(key);
          }}
        />
      </Sider>
      <Layout>
        <Header className="flex items-center justify-between px-4">
          <Space>
            <Select
              allowClear
              placeholder="全部授权租户"
              style={{ width: 220 }}
              value={tenantId}
              onChange={(value) => setTenantId(value)}
              options={(tenants.data ?? []).map((item) => ({
                value: item.id,
                label: `${item.name} (${item.code})`,
              }))}
            />
            <Tag color={me.data?.platform_role === 'ADMIN' ? 'gold' : 'blue'}>
              {me.data?.platform_role === 'ADMIN' ? '平台管理员' : '只读查看者'}
            </Tag>
          </Space>
          <Space>
            <span className="text-sm">{me.data?.display_name}</span>
            <ThemeSettingsTrigger variant="button" />
            <Button
              icon={<LogoutOutlined />}
              onClick={async () => {
                try {
                  await logoutAccount();
                } finally {
                  expireSession();
                  client.clear();
                  navigate('/login', { replace: true });
                }
              }}
            >
              退出
            </Button>
          </Space>
        </Header>
        <Content className="overflow-auto p-5">
          <Outlet />
        </Content>
      </Layout>
    </Layout>
  );
}
