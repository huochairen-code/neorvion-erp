import { api, unwrap } from './client';
export const TERMINAL_ADS = new Set(['COMPLETED', 'PARTIAL_SUCCESS', 'FAILED']);
export const fetchAdvertisingOptions = (signal) => unwrap(api.get('/api/v1/advertising/options', { signal }));
export const searchAdvertisingProducts = (params, signal) => unwrap(api.get('/api/v1/advertising/products', { signal, params }));
export const getAdvertisingProduct = (id, signal) => unwrap(api.get(`/api/v1/advertising/products/${id}`, { signal }));
export const createAdvertisingProject = (payload) => unwrap(api.post('/api/v1/advertising/projects', payload));
export const listAdvertisingProjects = (params, signal) => unwrap(api.get('/api/v1/advertising/projects', { signal, params }));
export const getAdvertisingProject = (id, signal) => unwrap(api.get(`/api/v1/advertising/projects/${id}`, { signal }));
export const generateAdvertisingPlan = (id, payload = {}) => unwrap(api.post(`/api/v1/advertising/projects/${id}/plan`, payload, {
    timeout: 60_000,
}));
export const patchAdvertisingPlan = (id, payload) => unwrap(api.patch(`/api/v1/advertising/projects/${id}/plan`, payload));
export const confirmAdvertisingImages = (id) => unwrap(api.post(`/api/v1/advertising/projects/${id}/confirm`));
export const retryAdvertisingImages = (id) => unwrap(api.post(`/api/v1/advertising/projects/${id}/retry-image`));
export async function exportAdvertisingProject(id) {
    const response = await api.post(`/api/v1/advertising/projects/${id}/export`, null, { responseType: 'blob' });
    const url = URL.createObjectURL(response.data);
    const link = document.createElement('a');
    link.href = url;
    link.download = `ad-${id}.zip`;
    link.click();
    URL.revokeObjectURL(url);
}
