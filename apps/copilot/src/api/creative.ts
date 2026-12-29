import type { ApiResponse } from '@neorvion/shared';
import { api, unwrap } from './client';

export interface CreativeSizeOption {
  ratio: string;
  size: string;
}

export interface CreativeCapabilities {
  provider: string;
  model: string;
  api_key_configured: boolean;
  sizes: CreativeSizeOption[];
  n_min: number;
  n_max: number;
  prompt_max: number;
  negative_prompt_max: number;
  prompt_extend_default: boolean;
  watermark_default: boolean;
  async_mode: boolean;
  progress: boolean;
  note: string;
  edit_model?: string;
  edit_sizes?: CreativeSizeOption[];
  edit_n_min?: number;
  edit_n_max?: number;
  edit_input_min?: number;
  edit_input_max?: number;
  edit_max_input_bytes?: number;
  edit_prompt_max?: number;
  edit_note?: string;
}

export interface CreativeResult {
  output_index: number;
  material_id: number;
  name: string | null;
  mime_type: string | null;
  width: number | null;
  height: number | null;
}

export interface CreativeInput {
  input_index: number;
  material_id: number;
  input_role: string;
  name: string | null;
  checksum: string | null;
  file_available: boolean | null;
}

export interface CreativeTask {
  id: number;
  task_type: string;
  entry_point: string;
  provider: string;
  model: string;
  prompt: string;
  negative_prompt: string;
  parameters: {
    size?: string;
    n?: number;
    prompt_extend?: boolean;
    watermark?: boolean;
    seed?: number | null;
    ratio?: string | null;
  };
  status: string;
  client_request_id: string;
  trace_id: string | null;
  provider_request_id: string | null;
  error_code: string | null;
  error_message: string | null;
  usage: Record<string, unknown>;
  duration_ms: number | null;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
  results: CreativeResult[];
  inputs?: CreativeInput[];
  expected_count: number;
}

export interface CreativeLineage {
  material_id: number;
  ancestors: Array<{
    material_id: number;
    task_id: number | null;
    prompt: string | null;
    status: string | null;
    created_at: string | null;
  }>;
  derivatives: Array<{
    material_id: number;
    task_id: number | null;
    prompt: string | null;
    status: string | null;
    created_at: string | null;
  }>;
}

export interface CreativeList {
  items: CreativeTask[];
  total: number;
  page: number;
  page_size: number;
}

export const TERMINAL_CREATIVE = new Set([
  'SUCCEEDED',
  'PARTIAL_SUCCESS',
  'FAILED',
  'CANCELLED',
  'SUBMISSION_UNKNOWN',
]);

export const fetchCreativeModels = (signal?: AbortSignal) =>
  unwrap(api.get<ApiResponse<CreativeCapabilities>>('/api/v1/creative/models', { signal }));

export const createGeneration = (payload: {
  prompt: string;
  negative_prompt?: string;
  size: string;
  ratio?: string;
  n: number;
  prompt_extend: boolean;
  watermark: boolean;
  seed?: number;
  client_request_id: string;
  entry_point?: string;
}) => unwrap(api.post<ApiResponse<CreativeTask>>('/api/v1/creative/generations', payload));

export const listGenerations = (
  params: {
    page?: number;
    page_size?: number;
    status?: string;
    model?: string;
    task_type?: string;
    q?: string;
    created_from?: string;
    created_to?: string;
    recent?: boolean;
  },
  signal?: AbortSignal,
) => unwrap(api.get<ApiResponse<CreativeList>>('/api/v1/creative/generations', { signal, params }));

export const getGeneration = (id: number, signal?: AbortSignal) =>
  unwrap(api.get<ApiResponse<CreativeTask>>(`/api/v1/creative/generations/${id}`, { signal }));

export const retryGeneration = (id: number) =>
  unwrap(api.post<ApiResponse<CreativeTask>>(`/api/v1/creative/generations/${id}/retry`));

export const cancelGeneration = (id: number) =>
  unwrap(api.post<ApiResponse<CreativeTask>>(`/api/v1/creative/generations/${id}/cancel`));

export const archiveGeneration = (id: number) =>
  unwrap(api.delete<ApiResponse<null>>(`/api/v1/creative/generations/${id}`));

export const createEdit = (payload: {
  prompt: string;
  source_material_ids: number[];
  negative_prompt?: string;
  size: string;
  n: number;
  prompt_extend: boolean;
  watermark: boolean;
  seed?: number;
  client_request_id: string;
  entry_point?: string;
}) => unwrap(api.post<ApiResponse<CreativeTask>>('/api/v1/creative/edits', payload));

export const fetchMaterialLineage = (materialId: number, signal?: AbortSignal) =>
  unwrap(api.get<ApiResponse<CreativeLineage>>(`/api/v1/creative/lineage/${materialId}`, { signal }));
