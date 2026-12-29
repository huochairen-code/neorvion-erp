import type { ApiResponse } from '@neorvion/shared';
import { api, unwrap } from './client';

export interface MaterialTag {
  id: number;
  name: string;
}

export interface MaterialFolder {
  id: number;
  name: string;
  material_count: number;
  created_at: string;
}

export interface Material {
  id: number;
  name: string;
  original_filename: string;
  mime_type: string;
  file_size: number;
  width: number;
  height: number;
  checksum: string;
  source_type: string;
  folder_id: number | null;
  folder_name: string | null;
  status: string;
  created_by: number;
  created_at: string;
  updated_at: string;
  deleted_at: string | null;
  tags: MaterialTag[];
  is_favorite: boolean;
  file_available: boolean | null;
}

export interface MaterialList {
  items: Material[];
  total: number;
  page: number;
  page_size: number;
}

export interface MaterialNav {
  total_active: number;
  total_deleted: number;
  favorite_count: number;
  folders: MaterialFolder[];
  tags: MaterialTag[];
}

export interface MaterialBatchResult {
  affected: number;
  failed_ids: number[];
}

export type MaterialListParams = {
  page?: number;
  page_size?: number;
  status?: string;
  folder_id?: number;
  uncategorized?: boolean;
  source_type?: string;
  mime_type?: string;
  tag_id?: number;
  favorite_only?: boolean;
  q?: string;
  sort?: string;
};

export const listMaterialNav = (signal?: AbortSignal) =>
  unwrap(api.get<ApiResponse<MaterialNav>>('/api/v1/materials/nav', { signal }));

export const listMaterials = (signal?: AbortSignal, params?: MaterialListParams) =>
  unwrap(api.get<ApiResponse<MaterialList>>('/api/v1/materials', { signal, params }));

export const getMaterial = (id: number, signal?: AbortSignal) =>
  unwrap(api.get<ApiResponse<Material>>(`/api/v1/materials/${id}`, { signal }));

export const uploadMaterial = (form: FormData) =>
  unwrap(
    api.post<ApiResponse<Material>>('/api/v1/materials', form, {
      timeout: 60_000,
    }),
  );

export const patchMaterial = (
  id: number,
  payload: { name?: string; folder_id?: number | null; clear_folder?: boolean; tags?: string[] },
) => unwrap(api.patch<ApiResponse<Material>>(`/api/v1/materials/${id}`, payload));

export const deleteMaterial = (id: number) =>
  unwrap(api.delete<ApiResponse<Material>>(`/api/v1/materials/${id}`));

export const restoreMaterial = (id: number) =>
  unwrap(api.post<ApiResponse<Material>>(`/api/v1/materials/${id}/restore`));

export const purgeMaterial = (id: number) =>
  unwrap(api.delete<ApiResponse<null>>(`/api/v1/materials/${id}/purge`));

export const favoriteMaterial = (id: number, enabled: boolean) =>
  unwrap(
    enabled
      ? api.post<ApiResponse<Material>>(`/api/v1/materials/${id}/favorite`)
      : api.delete<ApiResponse<Material>>(`/api/v1/materials/${id}/favorite`),
  );

export const createMaterialFolder = (name: string) =>
  unwrap(api.post<ApiResponse<MaterialFolder>>('/api/v1/materials/folders', { name }));

export const renameMaterialFolder = (id: number, name: string) =>
  unwrap(api.patch<ApiResponse<MaterialFolder>>(`/api/v1/materials/folders/${id}`, { name }));

export const deleteMaterialFolder = (id: number) =>
  unwrap(api.delete<ApiResponse<null>>(`/api/v1/materials/folders/${id}`));

export const batchMaterials = (
  action: 'delete' | 'restore' | 'purge' | 'move',
  ids: number[],
  folder_id?: number | null,
) =>
  unwrap(
    api.post<ApiResponse<MaterialBatchResult>>('/api/v1/materials/batch', {
      action,
      ids,
      folder_id: folder_id ?? undefined,
    }),
  );

export async function fetchMaterialBlob(
  id: number,
  kind: 'preview' | 'original' | 'download',
  signal?: AbortSignal,
) {
  const url =
    kind === 'download'
      ? `/api/v1/materials/${id}/download`
      : `/api/v1/materials/${id}/preview`;
  const response = await api.get<Blob>(url, {
    signal,
    params: kind === 'original' ? { original: true } : undefined,
    responseType: 'blob',
    timeout: 60_000,
  });
  return response.data;
}

export async function downloadMaterialFile(id: number, filename: string) {
  const blob = await fetchMaterialBlob(id, 'download');
  const href = URL.createObjectURL(blob);
  const link = document.createElement('a');
  link.href = href;
  link.download = filename;
  link.click();
  URL.revokeObjectURL(href);
}

export async function batchDownloadMaterials(ids: number[]) {
  const response = await api.post<Blob>(
    '/api/v1/materials/batch-download',
    { action: 'download', ids },
    { responseType: 'blob', timeout: 120_000 },
  );
  const href = URL.createObjectURL(response.data);
  const link = document.createElement('a');
  link.href = href;
  link.download = 'materials.zip';
  link.click();
  URL.revokeObjectURL(href);
}
