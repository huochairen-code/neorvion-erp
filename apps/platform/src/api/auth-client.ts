import axios, { isCancel } from 'axios';
import { toApiError } from './http';

export const authClient = axios.create({
  baseURL: import.meta.env.VITE_IAM_API_BASE_URL || 'http://localhost:8010',
  timeout: 8000,
  withCredentials: true,
});

function readCookie(name: string): string {
  const match = document.cookie.match(new RegExp(`(?:^|; )${name}=([^;]*)`));
  return match ? decodeURIComponent(match[1]) : '';
}

authClient.interceptors.request.use((config) => {
  config.skipAuthRefresh = true;
  delete config.headers.Authorization;
  const url = config.url ?? '';
  config.headers['X-App-Context'] = 'platform';
  if (url.includes('/api/v1/auth/refresh') || url.includes('/api/v1/auth/logout')) {
    const csrf = readCookie('neorvion_platform_csrf') || readCookie('neorvion_csrf');
    if (csrf) config.headers['X-CSRF-Token'] = csrf;
  }
  return config;
});

authClient.interceptors.response.use(
  (response) => response,
  (error: unknown) => {
    if (isCancel(error)) return Promise.reject(error);
    return Promise.reject(toApiError(error));
  },
);
