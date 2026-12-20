import { ApiError, canAccess, tenantMyPermissionsQueryKey, type PermissionMode } from '@neorvion/shared';
import { useQuery } from '@tanstack/react-query';
import { fetchMyPermissions } from '@/api/permissions';
import { useKnowledgeTenantStore } from '@/stores/tenant-runtime';

const EMPTY_PERMISSIONS: string[] = [];
const EMPTY_ROLES: string[] = [];

export function usePermissions() {
  const tenantId = useKnowledgeTenantStore((state) => state.currentTenantId);
  const query = useQuery({
    queryKey: tenantMyPermissionsQueryKey(tenantId),
    // 不把 React Query 的 AbortSignal 传给 axios：Wujie / StrictMode 卸载会把
    // 请求打成「已取消」，Knowledge 侧未完成的连接还会卡住后续 HTTP。
    queryFn: () => fetchMyPermissions(),
    enabled: tenantId != null,
    staleTime: 30_000,
    refetchOnWindowFocus: true,
    refetchOnMount: true,
    placeholderData: undefined,
  });
  const permissions = query.data?.permissions ?? EMPTY_PERMISSIONS;
  const roles = query.data?.roles ?? EMPTY_ROLES;

  return {
    tenantId,
    roles,
    permissions,
    isLoading: tenantId != null && query.isPending,
    isError: query.isError,
    errorMessage: query.error instanceof ApiError ? query.error.message : query.error ? '权限查询失败' : undefined,
    isFetching: query.isFetching,
    hasPermission: (code: string) => canAccess(permissions, [code]),
    hasAnyPermission: (codes: readonly string[]) => canAccess(permissions, codes, 'any'),
    hasAllPermissions: (codes: readonly string[]) => canAccess(permissions, codes, 'all'),
    can: (codes: readonly string[], mode: PermissionMode = 'all') =>
      canAccess(permissions, codes, mode),
  };
}
