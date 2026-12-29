import { api, unwrap } from './client';
export const TERMINAL_CREATIVE = new Set([
    'SUCCEEDED',
    'PARTIAL_SUCCESS',
    'FAILED',
    'CANCELLED',
    'SUBMISSION_UNKNOWN',
]);
export const fetchCreativeModels = (signal) => unwrap(api.get('/api/v1/creative/models', { signal }));
export const createGeneration = (payload) => unwrap(api.post('/api/v1/creative/generations', payload));
export const listGenerations = (params, signal) => unwrap(api.get('/api/v1/creative/generations', { signal, params }));
export const getGeneration = (id, signal) => unwrap(api.get(`/api/v1/creative/generations/${id}`, { signal }));
export const retryGeneration = (id) => unwrap(api.post(`/api/v1/creative/generations/${id}/retry`));
export const cancelGeneration = (id) => unwrap(api.post(`/api/v1/creative/generations/${id}/cancel`));
export const archiveGeneration = (id) => unwrap(api.delete(`/api/v1/creative/generations/${id}`));
export const createEdit = (payload) => unwrap(api.post('/api/v1/creative/edits', payload));
export const fetchMaterialLineage = (materialId, signal) => unwrap(api.get(`/api/v1/creative/lineage/${materialId}`, { signal }));
