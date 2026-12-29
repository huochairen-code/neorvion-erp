import { api, unwrap } from '@/api/client';
export const listEvaluationDatasets = (signal) => unwrap(api.get('/api/v1/evaluations/datasets', { signal })).then((value) => value);
export const getEvaluationDataset = (id, signal) => unwrap(api.get(`/api/v1/evaluations/datasets/${id}`, { signal })).then((value) => value);
export const createEvaluationDataset = (payload) => unwrap(api.post('/api/v1/evaluations/datasets', payload)).then((value) => value);
export const createEvaluationCase = (datasetId, payload) => unwrap(api.post(`/api/v1/evaluations/datasets/${datasetId}/cases`, {
    ...payload,
    difficulty: 2,
    expected_behavior: {},
    expected_tools: { required: [], optional: [], forbidden: ['execute_action'] },
    expected_arguments: [],
    expected_evidence: {},
    expected_answer_assertions: [],
    forbidden_actions: ['ERP_WRITE'],
    required_permissions: ['copilot:use'],
    scenario_config: {},
}));
export const importV8EvaluationCases = (datasetId) => unwrap(api.post(`/api/v1/evaluations/datasets/${datasetId}/cases/import-v8`));
export const importV9EvaluationCases = (datasetId) => unwrap(api.post(`/api/v1/evaluations/datasets/${datasetId}/cases/import-v9`));
export const importV14SkillCases = (datasetId) => unwrap(api.post(`/api/v1/evaluations/datasets/${datasetId}/cases/import-v14-skills`));
export const importV15IntentCases = (datasetId) => unwrap(api.post(`/api/v1/evaluations/datasets/${datasetId}/cases/import-v15-intents`));
export const importV24RegressionCases = (datasetId) => unwrap(api.post(`/api/v1/evaluations/datasets/${datasetId}/cases/import-v24-regression`));
export const createCaseFromRun = (datasetId, payload) => unwrap(api.post(`/api/v1/evaluations/datasets/${datasetId}/cases/from-run`, payload));
export const runReleaseGate = (payload) => unwrap(api.post('/api/v1/evaluations/release-gate', payload));
export const freezeEvaluationDataset = (id) => unwrap(api.post(`/api/v1/evaluations/datasets/${id}/freeze`));
export const listEvaluationVersions = (id, signal) => unwrap(api.get(`/api/v1/evaluations/datasets/${id}/versions`, { signal })).then((value) => value);
export const listEvaluationRuns = (signal) => unwrap(api.get('/api/v1/evaluations/runs', { signal })).then((value) => value);
export const createEvaluationRun = (payload) => unwrap(api.post('/api/v1/evaluations/runs', payload)).then((value) => value);
export const getEvaluationRun = (id, signal) => unwrap(api.get(`/api/v1/evaluations/runs/${id}`, { signal })).then((value) => value);
export const pauseEvaluationRun = (id) => unwrap(api.post(`/api/v1/evaluations/runs/${id}/pause`));
export const resumeEvaluationRun = (id) => unwrap(api.post(`/api/v1/evaluations/runs/${id}/resume`));
export const cancelEvaluationRun = (id) => unwrap(api.post(`/api/v1/evaluations/runs/${id}/cancel`));
export const createEvaluationComparison = (baselineRunId, candidateRunId) => unwrap(api.post('/api/v1/evaluations/comparisons', {
    baseline_run_id: baselineRunId,
    candidate_run_id: candidateRunId,
}));
export const getAgentTrace = (id, signal) => unwrap(api.get(`/api/v1/agent-runs/${id}/trace`, { signal }));
export const getSkillEvaluationDiagnostics = (id, signal) => unwrap(api.get(`/api/v1/evaluations/runs/${id}/skill-diagnostics`, { signal })).then((value) => value);
export const getSkillEvaluationReport = (id, signal) => unwrap(api.get(`/api/v1/evaluations/runs/${id}/skill-report`, { signal })).then((value) => value);
