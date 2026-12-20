import axios, { isCancel, type AxiosError, type InternalAxiosRequestConfig } from 'axios';
import {
  ApiError,
  createSessionRefresh,
  createAuthRequestAdapter,
  type ApiResponse,
  type TokenPayload,
} from '@neorvion/shared';
import { useAuthStore } from '@/stores/auth-store';
import { authClient } from './auth-client';
import { toApiError, unwrapApi } from './http';

export const apiClient = axios.create({
  baseURL: import.meta.env.VITE_API_BASE_URL || 'http://localhost:8014',
  timeout: Number(import.meta.env.VITE_API_TIMEOUT_MS || 15000),
  withCredentials: true,
});

const iamClient = axios.create({
  baseURL: import.meta.env.VITE_IAM_API_BASE_URL || 'http://localhost:8010',
  timeout: 8000,
  withCredentials: true,
});

const sessionRefresh = createSessionRefresh({
  refresh: async (signal) =>
    (
      await unwrapApi(
        authClient.post<ApiResponse<TokenPayload>>('/api/v1/auth/refresh', undefined, { signal }),
      )
    ).access_token,
  getToken: () => useAuthStore.getState().accessToken,
  updateToken: (token) => useAuthStore.getState().markAuthenticated(token),
  onExpired: expireSession,
  isInvalidRefresh: (error) => error instanceof ApiError && error.status === 401,
});

const auth = createAuthRequestAdapter({
  getToken: () => useAuthStore.getState().accessToken,
  getContext: () => String(sessionRefresh.version()),
  getRefresh: () => refreshSession,
  expireSession,
});

export function refreshSession(): Promise<string> {
  return sessionRefresh.refresh();
}

export function expireSession() {
  sessionRefresh.invalidate();
  useAuthStore.getState().markUnauthenticated();
}

export function clearSessionAndCache(clear?: () => void) {
  expireSession();
  clear?.();
}

export async function restoreSession(): Promise<string | null> {
  try {
    return await refreshSession();
  } catch (error) {
    if (useAuthStore.getState().status !== 'authenticated') {
      useAuthStore.getState().markUnauthenticated();
    }
    if (error instanceof ApiError && error.status === 401) return null;
    throw error;
  }
}

function attachAuth(client: typeof apiClient) {
  client.interceptors.request.use((config) => auth.attach(config));
  client.interceptors.response.use(
    (response) => response,
    async (error: AxiosError<ApiResponse<unknown>>) => {
      if (isCancel(error)) return Promise.reject(error);
      const original = error.config as InternalAxiosRequestConfig | undefined;
      const apiError = toApiError(error);
      if (apiError instanceof ApiError) {
        const result = await auth.recover(original, apiError, (config) => client.request(config));
        if (result) return result;
      }
      return Promise.reject(apiError);
    },
  );
}

attachAuth(apiClient);
attachAuth(iamClient);

export { unwrapApi, iamClient };
