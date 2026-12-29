import { api, unwrap } from './client';
export const listMaterialNav = (signal) => unwrap(api.get('/api/v1/materials/nav', { signal }));
export const listMaterials = (signal, params) => unwrap(api.get('/api/v1/materials', { signal, params }));
export const getMaterial = (id, signal) => unwrap(api.get(`/api/v1/materials/${id}`, { signal }));
export const uploadMaterial = (form) => unwrap(api.post('/api/v1/materials', form, {
    timeout: 60_000,
}));
export const patchMaterial = (id, payload) => unwrap(api.patch(`/api/v1/materials/${id}`, payload));
export const deleteMaterial = (id) => unwrap(api.delete(`/api/v1/materials/${id}`));
export const restoreMaterial = (id) => unwrap(api.post(`/api/v1/materials/${id}/restore`));
export const purgeMaterial = (id) => unwrap(api.delete(`/api/v1/materials/${id}/purge`));
export const favoriteMaterial = (id, enabled) => unwrap(enabled
    ? api.post(`/api/v1/materials/${id}/favorite`)
    : api.delete(`/api/v1/materials/${id}/favorite`));
export const createMaterialFolder = (name) => unwrap(api.post('/api/v1/materials/folders', { name }));
export const renameMaterialFolder = (id, name) => unwrap(api.patch(`/api/v1/materials/folders/${id}`, { name }));
export const deleteMaterialFolder = (id) => unwrap(api.delete(`/api/v1/materials/folders/${id}`));
export const batchMaterials = (action, ids, folder_id) => unwrap(api.post('/api/v1/materials/batch', {
    action,
    ids,
    folder_id: folder_id ?? undefined,
}));
export async function fetchMaterialBlob(id, kind, signal) {
    const url = kind === 'download'
        ? `/api/v1/materials/${id}/download`
        : `/api/v1/materials/${id}/preview`;
    const response = await api.get(url, {
        signal,
        params: kind === 'original' ? { original: true } : undefined,
        responseType: 'blob',
        timeout: 60_000,
    });
    return response.data;
}
export async function downloadMaterialFile(id, filename) {
    const blob = await fetchMaterialBlob(id, 'download');
    const href = URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = href;
    link.download = filename;
    link.click();
    URL.revokeObjectURL(href);
}
export async function batchDownloadMaterials(ids) {
    const response = await api.post('/api/v1/materials/batch-download', { action: 'download', ids }, { responseType: 'blob', timeout: 120_000 });
    const href = URL.createObjectURL(response.data);
    const link = document.createElement('a');
    link.href = href;
    link.download = 'materials.zip';
    link.click();
    URL.revokeObjectURL(href);
}
