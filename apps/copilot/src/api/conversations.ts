import type { ApiResponse } from '@neorvion/shared';
import { api, unwrap } from './client';
import type { BusinessTask, Conversation, ConversationDetail, ConversationList } from '@/types';

export const listConversations = (
  signal?: AbortSignal,
  params?: { page?: number; page_size?: number },
) =>
  unwrap(api.get<ApiResponse<ConversationList>>('/api/v1/conversations', { signal, params }));

export const getConversation = (id: number, signal?: AbortSignal) =>
  unwrap(
    api.request<ApiResponse<ConversationDetail>>({
      method: 'GET',
      url: `/api/v1/conversations/${id}`,
      signal,
    }),
  );

export const createConversation = (title = '新对话') =>
  unwrap(api.post<ApiResponse<Conversation>>('/api/v1/conversations', { title }));

export const renameConversation = (id: number, title: string) =>
  unwrap(api.patch<ApiResponse<Conversation>>(`/api/v1/conversations/${id}`, { title }));

export const deleteConversation = (id: number) => api.delete(`/api/v1/conversations/${id}`);

export const focusConversationTask = (conversationId: number, taskId: number) =>
  unwrap(api.post<ApiResponse<BusinessTask>>(`/api/v1/conversations/${conversationId}/tasks/${taskId}/focus`));

export const cancelConversationTask = (conversationId: number, taskId: number, expectedVersion?: number) =>
  unwrap(
    api.post<ApiResponse<BusinessTask>>(`/api/v1/conversations/${conversationId}/tasks/${taskId}/cancel`, {
      expected_version: expectedVersion,
    }),
  );

export const upsertMessageFeedback = (
  conversationId: number,
  messageId: number,
  payload: { rating: 'UP' | 'DOWN'; reason?: string; comment?: string; expected_answer?: string },
) =>
  unwrap(
    api.put<ApiResponse<import('@/types').MessageFeedback>>(
      `/api/v1/conversations/${conversationId}/messages/${messageId}/feedback`,
      payload,
    ),
  );
