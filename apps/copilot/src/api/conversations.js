import { api, unwrap } from './client';
export const listConversations = (signal, params) => unwrap(api.get('/api/v1/conversations', { signal, params }));
export const getConversation = (id, signal) => unwrap(api.request({
    method: 'GET',
    url: `/api/v1/conversations/${id}`,
    signal,
}));
export const createConversation = (title = '新对话') => unwrap(api.post('/api/v1/conversations', { title }));
export const renameConversation = (id, title) => unwrap(api.patch(`/api/v1/conversations/${id}`, { title }));
export const deleteConversation = (id) => api.delete(`/api/v1/conversations/${id}`);
export const focusConversationTask = (conversationId, taskId) => unwrap(api.post(`/api/v1/conversations/${conversationId}/tasks/${taskId}/focus`));
export const cancelConversationTask = (conversationId, taskId, expectedVersion) => unwrap(api.post(`/api/v1/conversations/${conversationId}/tasks/${taskId}/cancel`, {
    expected_version: expectedVersion,
}));
export const upsertMessageFeedback = (conversationId, messageId, payload) => unwrap(api.put(`/api/v1/conversations/${conversationId}/messages/${messageId}/feedback`, payload));
