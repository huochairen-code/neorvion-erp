import type { ApiResponse } from '@neorvion/shared';
import { api, unwrap } from './client';

export interface MemorySource {
  id: number;
  conversation_id: number | null;
  business_task_id: number | null;
  agent_run_id: number | null;
  message_id: number | null;
  extraction_job_id: number | null;
  created_at: string;
  conversation_accessible: boolean;
}

export interface UserMemory {
  id: number;
  memory_type: string;
  memory_key: string;
  content: string;
  structured_value: Record<string, unknown>;
  status: string;
  source: string;
  explicit: boolean;
  confidence: number | null;
  version: number;
  last_confirmed_at: string | null;
  created_at: string;
  updated_at: string;
  sources: MemorySource[];
  scope: string;
  source_service: string;
  owner_service: string;
  allowed_services: string[];
}

export interface MemoryList {
  items: UserMemory[];
  total: number;
  page: number;
  page_size: number;
}

export interface MemoryGrant {
  target_service: string;
  status: string;
  granted_at: string | null;
  revoked_at: string | null;
}

export interface MemorySettings {
  auto_extract_enabled: boolean;
  cross_service_share_enabled: boolean;
  grants: MemoryGrant[];
}

export interface MemoryExtractionJob {
  id: number;
  conversation_id: number | null;
  user_message_id: number | null;
  assistant_message_id: number;
  status: string;
  skip_reason: string | null;
  error_message: string | null;
  retry_count: number;
  extracted_count: number;
  written_count: number;
  candidate_count: number;
  skipped_count: number;
  model_latency_ms: number | null;
  prompt_tokens: number | null;
  completion_tokens: number | null;
  created_at: string;
  completed_at: string | null;
}

export interface MemoryJobList {
  items: MemoryExtractionJob[];
  total: number;
  page: number;
  page_size: number;
}

export const listMemories = (
  signal?: AbortSignal,
  params?: { memory_type?: string; status?: string; page?: number; page_size?: number },
) => unwrap(api.get<ApiResponse<MemoryList>>('/api/v1/memories', { signal, params }));

export const getMemorySettings = (signal?: AbortSignal) =>
  unwrap(api.get<ApiResponse<MemorySettings>>('/api/v1/memories/settings', { signal }));

export const patchMemorySettings = (payload: {
  auto_extract_enabled?: boolean;
  cross_service_share_enabled?: boolean;
}) => unwrap(api.patch<ApiResponse<MemorySettings>>('/api/v1/memories/settings', payload));

export const shareMemory = (id: number, target_service: string, enabled: boolean) =>
  unwrap(api.post<ApiResponse<UserMemory>>(`/api/v1/memories/${id}/share`, { target_service, enabled }));

export const patchMemoryGrant = (target_service: string, enabled: boolean) =>
  unwrap(api.post<ApiResponse<MemorySettings>>('/api/v1/memories/grants', { target_service, enabled }));

export const patchMemory = (id: number, payload: { content?: string; structured_value?: Record<string, unknown> }) =>
  unwrap(api.patch<ApiResponse<UserMemory>>(`/api/v1/memories/${id}`, payload));

export const confirmMemory = (id: number) =>
  unwrap(api.post<ApiResponse<UserMemory>>(`/api/v1/memories/${id}/confirm`));

export const rejectMemory = (id: number) =>
  unwrap(api.post<ApiResponse<UserMemory>>(`/api/v1/memories/${id}/reject`));

export const deleteMemory = (id: number) =>
  unwrap(api.delete<ApiResponse<UserMemory>>(`/api/v1/memories/${id}`));

export const openMemorySource = (memoryId: number, conversationId: number) =>
  unwrap(api.get<ApiResponse<{ conversation_id: number }>>(`/api/v1/memories/${memoryId}/sources/${conversationId}`));

export const listMemoryJobs = (signal?: AbortSignal, params?: { page?: number; page_size?: number }) =>
  unwrap(api.get<ApiResponse<MemoryJobList>>('/api/v1/memories/jobs', { signal, params }));
