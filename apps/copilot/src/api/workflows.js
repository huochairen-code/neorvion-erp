import { api, unwrap } from './client';
export const modelStatus = (signal) => unwrap(api.get('/api/v1/model-status', { signal }));
export const listWorkflows = (signal) => unwrap(api.get('/api/v1/workflows', { signal }));
export const getWorkflow = (id, signal) => unwrap(api.get(`/api/v1/workflows/${id}`, { signal }));
export const createWorkflow = (workflow_type, input, conversation_id) => unwrap(api.post('/api/v1/workflows', { workflow_type, input, conversation_id, idempotency_key: crypto.randomUUID() }));
export const resumeWorkflow = (id, input) => unwrap(api.post(`/api/v1/workflows/${id}/resume`, { input }));
export const retryWorkflow = (id) => unwrap(api.post(`/api/v1/workflows/${id}/retry`));
export const cancelWorkflow = (id) => unwrap(api.post(`/api/v1/workflows/${id}/cancel`));
