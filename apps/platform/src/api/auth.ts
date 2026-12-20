import type { ApiResponse, TokenPayload, UserProfile } from '@neorvion/shared';
import { encryptAuthPassword } from '@/lib/password';
import { authClient } from './auth-client';
import { unwrapApi } from './http';
import { iamClient } from './client';

export async function loginAccount(payload: { email: string; password: string }) {
  const encrypted = await encryptAuthPassword(payload.password);
  return unwrapApi(
    authClient.post<ApiResponse<TokenPayload>>('/api/v1/auth/login', {
      email: payload.email,
      app_context: 'platform',
      ...encrypted,
    }),
  );
}

export function logoutAccount() {
  return unwrapApi(authClient.post<ApiResponse<null>>('/api/v1/auth/logout'));
}

export function fetchIamProfile() {
  return unwrapApi(iamClient.get<ApiResponse<UserProfile>>('/api/v1/auth/me'));
}
