import type { ApiResponse } from '@neorvion/shared';
import { api, unwrap } from './client';
import type { CreativeTask } from './creative';

export interface AdvertisingPlan {
  product_summary: string;
  selling_points: string[];
  headline: string;
  primary_text: string;
  description: string;
  cta: string;
  keywords: string[];
  image_prompt: string;
  negative_prompt: string;
  warnings: string[];
}

export interface AdvertisingRevision {
  id: number;
  project_id: number;
  revision_index: number;
  plan: AdvertisingPlan;
  plan_source: string;
  source_material_ids: number[];
  image_size: string;
  image_ratio: string;
  image_n: number;
  prompt_extend: boolean;
  watermark: boolean;
  creative_task_id: number | null;
  llm_model: string | null;
  llm_usage: Record<string, unknown>;
  warnings: string[];
  confirmed_at: string | null;
  created_at: string;
  creative_task?: CreativeTask | null;
}

export interface AdvertisingProject {
  id: number;
  name: string;
  source_type: string;
  erp_product_id: number | null;
  erp_sku_id: number | null;
  product_snapshot: Record<string, unknown>;
  platform: string;
  market: string;
  language: string;
  style: string;
  form: string;
  extra_requirements: string;
  parameters: Record<string, unknown>;
  status: string;
  current_revision_id: number | null;
  error_code: string | null;
  error_message: string | null;
  trace_id: string | null;
  created_at: string;
  updated_at: string;
  current_revision: AdvertisingRevision | null;
  revisions: AdvertisingRevision[];
}

export interface AdvertisingList {
  items: AdvertisingProject[];
  total: number;
  page: number;
  page_size: number;
}

export interface AdvertisingOptions {
  platforms: Array<{ value: string; label: string }>;
  markets: Array<{ value: string; label: string }>;
  languages: Array<{ value: string; label: string }>;
  styles: Array<{ value: string; label: string }>;
  forms: Array<{ value: string; label: string }>;
  note: string;
}

export interface ErpProductList {
  items: Array<{
    id: number;
    name: string;
    code: string;
    brand_name?: string | null;
    category_name?: string | null;
    sku_count?: number;
    status: string;
  }>;
  total: number;
  page: number;
  page_size: number;
}

export interface ErpProductDetail {
  id: number;
  name: string;
  code: string;
  brand_name?: string | null;
  category_name?: string | null;
  description?: string | null;
  status: string;
  skus?: Array<{
    id: number;
    sku_code: string;
    name: string;
    spec_values?: Record<string, string>;
  }>;
}

export const TERMINAL_ADS = new Set(['COMPLETED', 'PARTIAL_SUCCESS', 'FAILED']);

export const fetchAdvertisingOptions = (signal?: AbortSignal) =>
  unwrap(api.get<ApiResponse<AdvertisingOptions>>('/api/v1/advertising/options', { signal }));

export const searchAdvertisingProducts = (
  params: { q?: string; page?: number; page_size?: number },
  signal?: AbortSignal,
) => unwrap(api.get<ApiResponse<ErpProductList>>('/api/v1/advertising/products', { signal, params }));

export const getAdvertisingProduct = (id: number, signal?: AbortSignal) =>
  unwrap(api.get<ApiResponse<ErpProductDetail>>(`/api/v1/advertising/products/${id}`, { signal }));

export const createAdvertisingProject = (payload: Record<string, unknown>) =>
  unwrap(api.post<ApiResponse<AdvertisingProject>>('/api/v1/advertising/projects', payload));

export const listAdvertisingProjects = (
  params: { page?: number; page_size?: number },
  signal?: AbortSignal,
) => unwrap(api.get<ApiResponse<AdvertisingList>>('/api/v1/advertising/projects', { signal, params }));

export const getAdvertisingProject = (id: number, signal?: AbortSignal) =>
  unwrap(api.get<ApiResponse<AdvertisingProject>>(`/api/v1/advertising/projects/${id}`, { signal }));

export const generateAdvertisingPlan = (
  id: number,
  payload: { refresh_product?: boolean; source_material_ids?: number[] } = {},
) =>
  unwrap(
    api.post<ApiResponse<AdvertisingProject>>(`/api/v1/advertising/projects/${id}/plan`, payload, {
      timeout: 60_000,
    }),
  );

export const patchAdvertisingPlan = (id: number, payload: Record<string, unknown>) =>
  unwrap(api.patch<ApiResponse<AdvertisingProject>>(`/api/v1/advertising/projects/${id}/plan`, payload));

export const confirmAdvertisingImages = (id: number) =>
  unwrap(api.post<ApiResponse<AdvertisingProject>>(`/api/v1/advertising/projects/${id}/confirm`));

export const retryAdvertisingImages = (id: number) =>
  unwrap(api.post<ApiResponse<AdvertisingProject>>(`/api/v1/advertising/projects/${id}/retry-image`));

export async function exportAdvertisingProject(id: number) {
  const response = await api.post(`/api/v1/advertising/projects/${id}/export`, null, { responseType: 'blob' });
  const url = URL.createObjectURL(response.data as Blob);
  const link = document.createElement('a');
  link.href = url;
  link.download = `ad-${id}.zip`;
  link.click();
  URL.revokeObjectURL(url);
}
