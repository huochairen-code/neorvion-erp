import {
  AppstoreOutlined,
  BookOutlined,
  RobotOutlined,
  LogoutOutlined,
  ShoppingOutlined,
  TeamOutlined,
  SafetyCertificateOutlined,
  UserOutlined,
} from '@ant-design/icons';
import {
  currentUserQueryKey,
  ERP_APP_NAME,
  IAM_APP_NAME,
  KNOWLEDGE_APP_NAME,
  COPILOT_APP_NAME,
  SHELL_ROUTES,
} from '@neorvion/shared';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { Avatar, Dropdown, Spin, Tooltip } from 'antd';
import type { ReactNode } from 'react';
import { useMemo } from 'react';
import { useLocation, useNavigate } from 'react-router-dom';
import { fetchCurrentUser, logoutAccount } from '@/api/auth';
import { invalidatePendingRefresh } from '@/api/client';
import { fetchMyPermissions, myPermissionsQueryKey } from '@/api/permissions';
import { ThemeSettingsTrigger } from '@neorvion/theme';
import { TenantSwitcher } from '@/components/TenantSwitcher';
import { getMicroApp, getMicroAppEntryHref } from '@/micro/apps';
import { getLastMicroHref } from '@/micro/last-location';
import { destroyAllMicroApps } from '@/micro/lifecycle';
import { MicroTenantRouteReset } from '@/micro/MicroTenantRouteReset';
import { useAuthStore } from '@/stores/auth-store';
import { useTenantStore } from '@/stores/tenant-store';

interface ShellLayoutProps {
  children: ReactNode;
}

export function ShellLayout({ children }: ShellLayoutProps) {
  const navigate = useNavigate();
  const location = useLocation();
  const queryClient = useQueryClient();
  const accessToken = useAuthStore((state) => state.accessToken);
  const resetAuth = useAuthStore((state) => state.reset);
  const resetTenant = useTenantStore((state) => state.reset);
  const isSwitching = useTenantStore((state) => state.isSwitching);
  const currentTenantId = useTenantStore((state) => state.currentTenantId);

  const { data: currentUser } = useQuery({
    queryKey: currentUserQueryKey(),
    queryFn: fetchCurrentUser,
    enabled: Boolean(accessToken),
  });
  const { data: myPermissions } = useQuery({
    queryKey: myPermissionsQueryKey(currentTenantId),
    queryFn: ({ signal }) => fetchMyPermissions(signal),
    enabled: Boolean(accessToken && currentTenantId && !isSwitching),
  });

  const selectedKey = location.pathname.startsWith(SHELL_ROUTES.erp)
    ? SHELL_ROUTES.erp
    : location.pathname.startsWith(SHELL_ROUTES.knowledge)
      ? SHELL_ROUTES.knowledge
      : location.pathname.startsWith(SHELL_ROUTES.copilot)
        ? SHELL_ROUTES.copilot
        : location.pathname.startsWith(SHELL_ROUTES.iam)
          ? SHELL_ROUTES.iam
          : location.pathname.startsWith(SHELL_ROUTES.workspaces)
            ? SHELL_ROUTES.workspaces
            : SHELL_ROUTES.home;

  const menuItems = useMemo(
    () => [
      { key: SHELL_ROUTES.home, icon: <AppstoreOutlined />, short: '工作台', label: '工作台' },
      { key: SHELL_ROUTES.workspaces, icon: <TeamOutlined />, short: '空间', label: '工作空间' },
      { key: SHELL_ROUTES.erp, icon: <ShoppingOutlined />, short: 'ERP', label: 'ERP 业务' },
      { key: SHELL_ROUTES.knowledge, icon: <BookOutlined />, short: '知识库', label: 'AI 知识库' },
      ...(myPermissions?.permissions.includes('copilot:use')
        ? [
            {
              key: SHELL_ROUTES.copilot,
              icon: <RobotOutlined />,
              short: 'Copilot',
              label: 'ERP Copilot',
            },
          ]
        : []),
      {
        key: SHELL_ROUTES.iam,
        icon: <SafetyCertificateOutlined />,
        short: '权限',
        label: '权限中心',
      },
    ],
    [myPermissions?.permissions],
  );

  const onLogout = async () => {
    invalidatePendingRefresh();
    try {
      await logoutAccount();
    } finally {
      resetTenant();
      resetAuth();
      queryClient.clear();
      destroyAllMicroApps();
      navigate(SHELL_ROUTES.login, { replace: true });
    }
  };

  const openApp = (key: string) => {
    if (key === SHELL_ROUTES.erp) {
      const app = getMicroApp(ERP_APP_NAME);
      navigate(getMicroAppEntryHref(app, getLastMicroHref(app.name)));
      return;
    }
    if (key === SHELL_ROUTES.knowledge) {
      const app = getMicroApp(KNOWLEDGE_APP_NAME);
      navigate(getMicroAppEntryHref(app, getLastMicroHref(app.name)));
      return;
    }
    if (key === SHELL_ROUTES.iam) {
      const app = getMicroApp(IAM_APP_NAME);
      navigate(getMicroAppEntryHref(app, getLastMicroHref(app.name)));
      return;
    }
    if (key === SHELL_ROUTES.copilot) {
      const app = getMicroApp(COPILOT_APP_NAME);
      navigate(getMicroAppEntryHref(app, getLastMicroHref(app.name)));
      return;
    }
    navigate(key);
  };
  return (
    <div className="nv-workbench shell-workbench">
      <MicroTenantRouteReset />
      <aside className="nv-app-rail" aria-label="应用导航">
        <div className="nv-rail-brand">
          <span className="nv-rail-mark" aria-label="Neorvion">
            N
          </span>
        </div>
        <nav className="nv-rail-nav">
          {menuItems.map((item) => (
            <Tooltip key={item.key} title={item.label} placement="right">
              <button
                type="button"
                className="nv-rail-item"
                aria-label={item.label}
                aria-current={selectedKey === item.key ? 'page' : undefined}
                onClick={() => openApp(item.key)}
              >
                {item.icon}
                <span>{item.short}</span>
              </button>
            </Tooltip>
          ))}
        </nav>
      </aside>
      <div className="nv-workbench-body">
        <header className="nv-topbar">
          <div className="nv-topbar-group shell-brand">
            <strong>Neorvion</strong>
            <span>跨境供应链 · V2.2.4</span>
          </div>
          <div className="nv-topbar-group">
            <TenantSwitcher />
            <ThemeSettingsTrigger />
            <Dropdown
              menu={{
                items: [
                  {
                    key: 'logout',
                    icon: <LogoutOutlined />,
                    label: '退出登录',
                    onClick: () => {
                      void onLogout();
                    },
                  },
                ],
              }}
            >
              <div className="nv-topbar-group cursor-pointer">
                <Avatar size={32} icon={<UserOutlined />} />
                <span className="text-sm">{currentUser?.display_name ?? '已登录'}</span>
              </div>
            </Dropdown>
          </div>
        </header>
        <main className="shell-content">
          {isSwitching ? (
            <div
              className="absolute inset-0 z-10 flex items-center justify-center text-sm text-[color:var(--nv-text-secondary)]"
              style={{ background: 'var(--nv-overlay)' }}
            >
              <Spin />
              <span className="ml-3">正在切换企业…</span>
            </div>
          ) : null}
          {children}
        </main>
      </div>
    </div>
  );
}
