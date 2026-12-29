import { api, unwrap } from './client';
export const listProposals = (signal, conversationId) => unwrap(api.get('/api/v1/action-proposals', {
    signal,
    params: { page: 1, page_size: 100, conversation_id: conversationId },
}));
export const getProposal = (id, signal) => unwrap(api.get(`/api/v1/action-proposals/${id}`, { signal }));
export const updateProposal = (proposal, payload) => unwrap(api.patch(`/api/v1/action-proposals/${proposal.id}`, {
    expected_revision: proposal.current_revision,
    action: { action_type: proposal.action_type, payload },
}));
export const validateProposal = (proposal) => unwrap(api.post(`/api/v1/action-proposals/${proposal.id}/validate`, {
    expected_revision: proposal.current_revision,
}));
export const cancelProposal = (proposal) => unwrap(api.post(`/api/v1/action-proposals/${proposal.id}/cancel`, {
    expected_revision: proposal.current_revision,
}));
export const listProposalRevisions = (id, signal) => unwrap(api.get(`/api/v1/action-proposals/${id}/revisions`, { signal }));
export const getCurrentIdentity = (signal) => unwrap(api.get('/api/v1/me', { signal }));
