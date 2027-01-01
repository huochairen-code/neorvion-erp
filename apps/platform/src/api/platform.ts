import type { ApiResponse } from '@neorvion/shared';
import { apiClient, unwrapApi } from './client';
import { useFilterStore } from '@/stores/filter-store';

function params(extra?: Record<string, string | number | boolean | undefined>) {
  const tenantId = useFilterStore.getState().tenantId;
  return { tenant_id: tenantId, ...extra };
}

export function getMe() {
  return unwrapApi(apiClient.get<ApiResponse<PlatformMe>>('/api/v1/me'));
}

export function getTenants() {
  return unwrapApi(apiClient.get<ApiResponse<PlatformTenant[]>>('/api/v1/tenants'));
}

export function getOverview() {
  return unwrapApi(apiClient.get<ApiResponse<Record<string, unknown>>>('/api/v1/overview', { params: params() }));
}

export function getDataOverview() {
  return unwrapApi(apiClient.get<ApiResponse<Record<string, unknown>>>('/api/v1/data/overview', { params: params() }));
}

export function getDataSources() {
  return unwrapApi(apiClient.get<ApiResponse<DataSource[]>>('/api/v1/data/sources'));
}

export function syncSource(code: string) {
  return unwrapApi(apiClient.post<ApiResponse<SyncJob>>(`/api/v1/data/sources/${code}/sync`, null, { params: params() }));
}

export function getSyncJobs(page = 1) {
  return unwrapApi(apiClient.get<ApiResponse<Page<SyncJob>>>('/api/v1/data/sync-jobs', { params: { page } }));
}

export function getMetrics() {
  return unwrapApi(apiClient.get<ApiResponse<MetricRow[]>>('/api/v1/data/metrics', { params: params() }));
}

export function getEvents(extra?: Record<string, string | number | undefined>) {
  return unwrapApi(apiClient.get<ApiResponse<Page<RuntimeEvent>>>('/api/v1/data/events', { params: params(extra) }));
}

export function getEvalOverview() {
  return unwrapApi(apiClient.get<ApiResponse<Record<string, unknown>>>('/api/v1/eval/overview', { params: params() }));
}

export function syncEvalTargets() {
  return unwrapApi(apiClient.post<ApiResponse<{ synced: number }>>('/api/v1/eval/targets/sync', null, { params: params() }));
}

export function getEvalTargets() {
  return unwrapApi(apiClient.get<ApiResponse<EvalTarget[]>>('/api/v1/eval/targets', { params: params() }));
}

export function createEvalJob(payload: {
  target_id: number;
  execution_kind?: string;
  coverage_scope?: string;
  enable_judge?: boolean;
  replay_of_job_id?: number;
  idempotency_key?: string;
}) {
  return unwrapApi(apiClient.post<ApiResponse<EvalJob>>('/api/v1/eval/jobs', payload, { params: params() }));
}

export function getEvalJobs(page = 1) {
  return unwrapApi(apiClient.get<ApiResponse<Page<EvalJob>>>('/api/v1/eval/jobs', { params: params({ page }) }));
}

export function getEvalJob(id: number) {
  return unwrapApi(apiClient.get<ApiResponse<EvalJobDetail>>(`/api/v1/eval/jobs/${id}`, { params: params() }));
}

export function getSecurityOverview() {
  return unwrapApi(apiClient.get<ApiResponse<Record<string, unknown>>>('/api/v1/security/overview', { params: params() }));
}

export function scanSecurity() {
  return unwrapApi(apiClient.post<ApiResponse<{ created: number }>>('/api/v1/security/scan', null, { params: params() }));
}

export function getSecurityEvents(page = 1, extra?: Record<string, string | number | undefined>) {
  return unwrapApi(
    apiClient.get<ApiResponse<Page<SecurityEvent>>>('/api/v1/security/events', { params: params({ page, ...extra }) }),
  );
}

export function getSecurityEvent(id: number) {
  return unwrapApi(apiClient.get<ApiResponse<SecurityEvent>>(`/api/v1/security/events/${id}`, { params: params() }));
}

export function handleSecurityEvent(id: number, action: string, comment?: string) {
  return unwrapApi(
    apiClient.post<ApiResponse<SecurityEvent>>(`/api/v1/security/events/${id}/handle`, { action, comment }, { params: params() }),
  );
}

export function getRiskRules() {
  return unwrapApi(apiClient.get<ApiResponse<RiskRule[]>>('/api/v1/security/rules'));
}

export function patchRiskRule(id: number, payload: Partial<Pick<RiskRule, 'enabled' | 'severity' | 'threshold'>>) {
  return unwrapApi(apiClient.patch<ApiResponse<RiskRule>>(`/api/v1/security/rules/${id}`, payload));
}

export function getAuditLogs(page = 1) {
  return unwrapApi(apiClient.get<ApiResponse<Page<AuditRow>>>('/api/v1/security/audit', { params: { page } }));
}

export function retrySyncJob(id: number) {
  return unwrapApi(apiClient.post<ApiResponse<SyncJob>>(`/api/v1/data/sync-jobs/${id}/retry`));
}

export function getSyncHealth() {
  return unwrapApi(apiClient.get<ApiResponse<Record<string, unknown>>>('/api/v1/data/sync-health', { params: params() }));
}

export function getTraces(page = 1, extra?: Record<string, string | number | boolean | undefined>) {
  return unwrapApi(
    apiClient.get<ApiResponse<Page<TraceRow>>>('/api/v1/data/traces', { params: params({ page, ...extra }) }),
  );
}

export function getTrace(source: string, tenantId: number, traceId: string) {
  return unwrapApi(
    apiClient.get<ApiResponse<Record<string, unknown>>>(
      `/api/v1/data/traces/${source}/${tenantId}/${encodeURIComponent(traceId)}`,
      { params: params() },
    ),
  );
}

export function getPerformance(hours = 24, extra?: { source_service?: string }) {
  return unwrapApi(
    apiClient.get<ApiResponse<Record<string, unknown>>>('/api/v1/data/performance', {
      params: params({ hours, source_service: extra?.source_service }),
    }),
  );
}

export function getGovernanceOverview(days = 30, extra?: { source_service?: string }) {
  return unwrapApi(
    apiClient.get<ApiResponse<Record<string, unknown>>>('/api/v1/data/governance/overview', {
      params: params({ days, source_service: extra?.source_service }),
    }),
  );
}

export function getGovernanceFeedbacks(page = 1, extra?: Record<string, string | number | undefined>) {
  return unwrapApi(
    apiClient.get<ApiResponse<Page<Record<string, unknown>>>>('/api/v1/data/governance/feedbacks', {
      params: params({ page, ...extra }),
    }),
  );
}

export function getGovernanceSamples(page = 1, extra?: Record<string, string | number | undefined>) {
  return unwrapApi(
    apiClient.get<ApiResponse<Page<Record<string, unknown>>>>('/api/v1/data/governance/samples', {
      params: params({ page, ...extra }),
    }),
  );
}

export function getGovernanceSample(id: number) {
  return unwrapApi(
    apiClient.get<ApiResponse<Record<string, unknown>>>(`/api/v1/data/governance/samples/${id}`, {
      params: params(),
    }),
  );
}

export function collectGovernanceFromTrace(payload: {
  source_service: string;
  tenant_id: number;
  trace_id: string;
  note?: string;
}) {
  return unwrapApi(
    apiClient.post<ApiResponse<Record<string, unknown>>>('/api/v1/data/governance/samples/from-trace', payload, {
      params: params(),
    }),
  );
}

export function createGovernanceSample(payload: Record<string, unknown>) {
  return unwrapApi(
    apiClient.post<ApiResponse<Record<string, unknown>>>('/api/v1/data/governance/samples', payload, {
      params: params(),
    }),
  );
}

export function ingestGovernanceFailures(hours = 24) {
  return unwrapApi(
    apiClient.post<ApiResponse<{ created_or_updated: number }>>(
      '/api/v1/data/governance/samples/ingest-failures',
      null,
      { params: params({ hours }) },
    ),
  );
}

export function cleanGovernanceSample(id: number) {
  return unwrapApi(
    apiClient.post<ApiResponse<Record<string, unknown>>>(`/api/v1/data/governance/samples/${id}/clean`, null, {
      params: params(),
    }),
  );
}

export function suggestGovernanceSample(id: number) {
  return unwrapApi(
    apiClient.post<ApiResponse<Record<string, unknown>>>(`/api/v1/data/governance/samples/${id}/suggest`, null, {
      params: params(),
    }),
  );
}

export function annotateGovernanceSample(
  id: number,
  payload: Record<string, unknown>,
  expectedVersion?: number,
  submitReview = false,
) {
  return unwrapApi(
    apiClient.post<ApiResponse<Record<string, unknown>>>(
      `/api/v1/data/governance/samples/${id}/annotate`,
      { payload, expected_version: expectedVersion, submit_review: submitReview },
      { params: params() },
    ),
  );
}

export function reviewGovernanceSample(id: number, decision: string, comment?: string, expectedVersion?: number) {
  return unwrapApi(
    apiClient.post<ApiResponse<Record<string, unknown>>>(
      `/api/v1/data/governance/samples/${id}/review`,
      { decision, comment, expected_version: expectedVersion },
      { params: params() },
    ),
  );
}

export function publishGovernanceSample(id: number, targetId: number, freeze = true, expectedVersion?: number) {
  return unwrapApi(
    apiClient.post<ApiResponse<Record<string, unknown>>>(
      `/api/v1/data/governance/samples/${id}/publish`,
      { target_id: targetId, freeze, expected_version: expectedVersion },
      { params: params() },
    ),
  );
}

export function compareEvalJobs(payload: { baseline_job_id: number; candidate_job_id: number }) {
  return unwrapApi(
    apiClient.post<ApiResponse<Record<string, unknown>>>('/api/v1/eval/compare', payload, { params: params() }),
  );
}

export function getEvalComparisons(page = 1) {
  return unwrapApi(
    apiClient.get<ApiResponse<Page<Record<string, unknown>>>>('/api/v1/eval/comparisons', { params: params({ page }) }),
  );
}

export function createRegressionCase(payload: Record<string, unknown>) {
  return unwrapApi(
    apiClient.post<ApiResponse<Record<string, unknown>>>('/api/v1/eval/regression-cases', payload, { params: params() }),
  );
}

export function getRegressionCases(page = 1) {
  return unwrapApi(
    apiClient.get<ApiResponse<Page<Record<string, unknown>>>>('/api/v1/eval/regression-cases', {
      params: params({ page }),
    }),
  );
}

export function confirmRegressionCase(
  id: number,
  status: string,
  extra?: Record<string, unknown>,
) {
  return unwrapApi(
    apiClient.post<ApiResponse<Record<string, unknown>>>(
      `/api/v1/eval/regression-cases/${id}/confirm`,
      { status, ...extra },
      { params: params() },
    ),
  );
}

export function cancelEvalJob(id: number) {
  return unwrapApi(apiClient.post<ApiResponse<EvalJob>>(`/api/v1/eval/jobs/${id}/cancel`, null, { params: params() }));
}

export function rescoreEvalJob(id: number) {
  return unwrapApi(apiClient.post<ApiResponse<EvalJob>>(`/api/v1/eval/jobs/${id}/rescore`, null, { params: params() }));
}

export function getExperimentCatalog() {
  return unwrapApi(apiClient.get<ApiResponse<Record<string, unknown>>>('/api/v1/eval/experiments/catalog'));
}

export function getExperiments(page = 1, status?: string) {
  return unwrapApi(
    apiClient.get<ApiResponse<Page<Experiment>>>(
      '/api/v1/eval/experiments',
      { params: params({ page, status }) },
    ),
  );
}

export function getExperiment(id: number) {
  return unwrapApi(apiClient.get<ApiResponse<ExperimentDetail>>(`/api/v1/eval/experiments/${id}`, { params: params() }));
}

export function createExperiment(payload: Record<string, unknown>) {
  return unwrapApi(apiClient.post<ApiResponse<ExperimentDetail>>('/api/v1/eval/experiments', payload, { params: params() }));
}

export function updateExperiment(id: number, payload: Record<string, unknown>) {
  return unwrapApi(
    apiClient.patch<ApiResponse<ExperimentDetail>>(`/api/v1/eval/experiments/${id}`, payload, { params: params() }),
  );
}

export function startExperiment(id: number) {
  return unwrapApi(
    apiClient.post<ApiResponse<ExperimentDetail>>(`/api/v1/eval/experiments/${id}/start`, null, { params: params() }),
  );
}

export function cancelExperiment(id: number) {
  return unwrapApi(
    apiClient.post<ApiResponse<ExperimentDetail>>(`/api/v1/eval/experiments/${id}/cancel`, null, { params: params() }),
  );
}

export function cloneExperiment(id: number) {
  return unwrapApi(
    apiClient.post<ApiResponse<ExperimentDetail>>(`/api/v1/eval/experiments/${id}/clone`, null, { params: params() }),
  );
}

export function compareExperiment(id: number) {
  return unwrapApi(
    apiClient.get<ApiResponse<Record<string, unknown>>>(`/api/v1/eval/experiments/${id}/compare`, { params: params() }),
  );
}

export function getExperimentCase(id: number, caseKey: string) {
  return unwrapApi(
    apiClient.get<ApiResponse<Record<string, unknown>>>(
      `/api/v1/eval/experiments/${id}/cases/${encodeURIComponent(caseKey)}`,
      { params: params() },
    ),
  );
}

export function getPromptVersions(purpose?: string) {
  return unwrapApi(
    apiClient.get<ApiResponse<PromptVersion[]>>('/api/v1/eval/prompts/versions', { params: params({ purpose }) }),
  );
}

export function createPromptVersion(payload: Record<string, unknown>) {
  return unwrapApi(
    apiClient.post<ApiResponse<PromptVersion>>('/api/v1/eval/prompts/versions', payload, { params: params() }),
  );
}

export function diffPromptVersions(leftId: number, rightId: number) {
  return unwrapApi(
    apiClient.get<ApiResponse<Record<string, unknown>>>('/api/v1/eval/prompts/diff', {
      params: params({ left_id: leftId, right_id: rightId }),
    }),
  );
}

export function getEvalCase(jobId: number, caseId: number) {
  return unwrapApi(
    apiClient.get<ApiResponse<Record<string, unknown>>>(`/api/v1/eval/jobs/${jobId}/cases/${caseId}`, {
      params: params(),
    }),
  );
}

export function getEvalPlans() {
  return unwrapApi(apiClient.get<ApiResponse<EvalPlan[]>>('/api/v1/eval/plans', { params: params() }));
}

export function createEvalPlan(payload: Record<string, unknown>) {
  return unwrapApi(apiClient.post<ApiResponse<EvalPlan>>('/api/v1/eval/plans', payload, { params: params() }));
}

export function patchEvalPlan(id: number, payload: Record<string, unknown>) {
  return unwrapApi(apiClient.patch<ApiResponse<EvalPlan>>(`/api/v1/eval/plans/${id}`, payload, { params: params() }));
}

export function triggerEvalPlan(id: number, payload?: Record<string, unknown>) {
  return unwrapApi(
    apiClient.post<ApiResponse<Record<string, unknown>>>(`/api/v1/eval/plans/${id}/trigger`, payload ?? {}, {
      params: params(),
    }),
  );
}

export function pauseEvalPlan(id: number) {
  return unwrapApi(apiClient.post<ApiResponse<EvalPlan>>(`/api/v1/eval/plans/${id}/pause`, null, { params: params() }));
}

export function resumeEvalPlan(id: number) {
  return unwrapApi(apiClient.post<ApiResponse<EvalPlan>>(`/api/v1/eval/plans/${id}/resume`, null, { params: params() }));
}

export function scanCandidates(hours = 24) {
  return unwrapApi(
    apiClient.post<ApiResponse<Record<string, number>>>('/api/v1/eval/candidates/scan', null, {
      params: params({ hours }),
    }),
  );
}

export function getGateResults(page = 1) {
  return unwrapApi(
    apiClient.get<ApiResponse<Page<Record<string, unknown>>>>('/api/v1/eval/gates', { params: params({ page }) }),
  );
}

export function queryGate(candidateJobId: number) {
  return unwrapApi(
    apiClient.get<ApiResponse<Record<string, unknown>>>('/api/v1/eval/gates/query', {
      params: params({ candidate_job_id: candidateJobId }),
    }),
  );
}

export function getReleases(page = 1) {
  return unwrapApi(
    apiClient.get<ApiResponse<Page<Record<string, unknown>>>>('/api/v1/eval/releases', { params: params({ page }) }),
  );
}

export function createRelease(payload: Record<string, unknown>) {
  return unwrapApi(
    apiClient.post<ApiResponse<Record<string, unknown>>>('/api/v1/eval/releases', payload, { params: params() }),
  );
}

export function evaluateRelease(id: number) {
  return unwrapApi(
    apiClient.post<ApiResponse<Record<string, unknown>>>(`/api/v1/eval/releases/${id}/evaluate`, null, {
      params: params(),
    }),
  );
}

export function decideRelease(id: number, decision: string, reason: string) {
  return unwrapApi(
    apiClient.post<ApiResponse<Record<string, unknown>>>(
      `/api/v1/eval/releases/${id}/decide`,
      { decision, reason },
      { params: params() },
    ),
  );
}

export function getReports(page = 1) {
  return unwrapApi(apiClient.get<ApiResponse<Page<Record<string, unknown>>>>('/api/v1/reports', { params: params({ page }) }));
}

export function getReport(id: number) {
  return unwrapApi(apiClient.get<ApiResponse<Record<string, unknown>>>(`/api/v1/reports/${id}`, { params: params() }));
}

export function createReport(payload: Record<string, unknown>) {
  return unwrapApi(apiClient.post<ApiResponse<Record<string, unknown>>>('/api/v1/reports', payload, { params: params() }));
}

export function getOptimizationOverview() {
  return unwrapApi(
    apiClient.get<ApiResponse<Record<string, unknown>>>('/api/v1/eval/optimization/overview', { params: params() }),
  );
}

export function convertRegressionToSample(id: number, force = false) {
  return unwrapApi(
    apiClient.post<ApiResponse<Record<string, unknown>>>(
      `/api/v1/eval/regression-cases/${id}/to-sample`,
      null,
      { params: params({ force }) },
    ),
  );
}

export function patchRegressionCase(id: number, payload: Record<string, unknown>) {
  return unwrapApi(
    apiClient.patch<ApiResponse<Record<string, unknown>>>(`/api/v1/eval/regression-cases/${id}`, payload, {
      params: params(),
    }),
  );
}

export function verifyRegressionCase(id: number, payload: Record<string, unknown>) {
  return unwrapApi(
    apiClient.post<ApiResponse<Record<string, unknown>>>(`/api/v1/eval/regression-cases/${id}/verify`, payload, {
      params: params(),
    }),
  );
}

export function linkRegressionExperiment(id: number, experimentId: number) {
  return unwrapApi(
    apiClient.post<ApiResponse<Record<string, unknown>>>(
      `/api/v1/eval/regression-cases/${id}/experiment`,
      null,
      { params: params({ experiment_id: experimentId }) },
    ),
  );
}

export function createSecurityEvalCase(eventId: number, targetId?: number) {
  return unwrapApi(
    apiClient.post<ApiResponse<Record<string, unknown>>>(
      `/api/v1/security/events/${eventId}/eval-case`,
      { target_id: targetId },
      { params: params() },
    ),
  );
}

export function getSecurityEvalOverview() {
  return unwrapApi(apiClient.get<ApiResponse<Record<string, unknown>>>('/api/v1/security/eval/overview', { params: params() }));
}

export function getSecurityScenarios(extra?: Record<string, string | boolean | undefined>) {
  return unwrapApi(
    apiClient.get<ApiResponse<{ items: SecurityScenario[]; summary: Record<string, unknown> }>>(
      '/api/v1/security/eval/scenarios',
      { params: params(extra) },
    ),
  );
}

export function createSecurityEvalJob(payload: {
  execution_kind?: string;
  category?: string;
  target_service?: string;
  isolated_env?: boolean;
  allow_isolated_write?: boolean;
  candidate_label?: string;
  git_commit_sha?: string;
}) {
  return unwrapApi(
    apiClient.post<ApiResponse<Record<string, unknown>>>('/api/v1/security/eval/jobs', payload, { params: params() }),
  );
}

export function getSecurityEvalJobs(page = 1) {
  return unwrapApi(
    apiClient.get<ApiResponse<Page<SecurityEvalJob>>>('/api/v1/security/eval/jobs', { params: params({ page }) }),
  );
}

export function getSecurityEvalJob(id: number) {
  return unwrapApi(
    apiClient.get<ApiResponse<{ job: Record<string, unknown>; cases: EvalCase[]; evaluators: Array<Record<string, unknown>> }>>(
      `/api/v1/security/eval/jobs/${id}`,
      { params: params() },
    ),
  );
}

export function cancelSecurityEvalJob(id: number) {
  return unwrapApi(
    apiClient.post<ApiResponse<Record<string, unknown>>>(`/api/v1/security/eval/jobs/${id}/cancel`, null, { params: params() }),
  );
}

export function getSecurityEvalReport(id: number) {
  return unwrapApi(
    apiClient.get<ApiResponse<Record<string, unknown>>>(`/api/v1/security/eval/jobs/${id}/report`, { params: params() }),
  );
}

export function compareSecurityEval(baselineJobId: number, candidateJobId: number) {
  return unwrapApi(
    apiClient.get<ApiResponse<Record<string, unknown>>>('/api/v1/security/eval/compare', {
      params: params({ baseline_job_id: baselineJobId, candidate_job_id: candidateJobId }),
    }),
  );
}

export function getSecurityFindings(page = 1, extra?: Record<string, string | undefined>) {
  return unwrapApi(
    apiClient.get<ApiResponse<Page<SecurityFinding>>>('/api/v1/security/eval/findings', { params: params({ page, ...extra }) }),
  );
}

export function getSecurityFinding(id: number) {
  return unwrapApi(apiClient.get<ApiResponse<Record<string, unknown>>>(`/api/v1/security/eval/findings/${id}`, { params: params() }));
}

export function handleSecurityFinding(id: number, action: string, comment?: string, evidence?: Record<string, unknown>) {
  return unwrapApi(
    apiClient.post<ApiResponse<SecurityEvent>>(
      `/api/v1/security/eval/findings/${id}/handle`,
      { action, comment, evidence },
      { params: params() },
    ),
  );
}

export function getSecurityRegression() {
  return unwrapApi(
    apiClient.get<ApiResponse<Array<Record<string, unknown>>>>('/api/v1/security/eval/regression', { params: params() }),
  );
}

export function getAlerts(page = 1) {
  return unwrapApi(
    apiClient.get<ApiResponse<Page<AlertRow>>>('/api/v1/security/alerts', { params: params({ page }) }),
  );
}

export function getAdminUsers(q?: string) {
  return unwrapApi(apiClient.get<ApiResponse<AdminUser[]>>('/api/v1/admin/users', { params: { q } }));
}

export function setAdminRole(userId: number, platform_role: string) {
  return unwrapApi(apiClient.patch<ApiResponse<AdminUser>>(`/api/v1/admin/users/${userId}/role`, { platform_role }));
}

export interface PlatformMe {
  user_id: number;
  email: string;
  display_name: string;
  platform_role: 'ADMIN' | 'VIEWER';
  is_platform_admin: boolean;
  status: string;
}

export interface PlatformTenant {
  id: number;
  name: string;
  code: string;
  status: string;
}

export interface Page<T> {
  items: T[];
  total: number;
  page: number;
  page_size: number;
}

export interface DataSource {
  id: number;
  service_code: string;
  service_type: string;
  display_name: string;
  status: string;
  last_sync_at: string | null;
  last_sync_status: string | null;
  last_error: string | null;
}

export interface SyncJob {
  id: number;
  source_service: string;
  trigger: string;
  status: string;
  tenant_ids: number[];
  stats: Record<string, unknown>;
  error_message: string | null;
  started_at: string | null;
  finished_at: string | null;
  created_at: string;
}

export interface MetricRow {
  id: number;
  source_service: string;
  tenant_id: number;
  metric_key: string;
  metric_value: number | null;
  currency: string | null;
  unit: string | null;
  availability: string;
  unavailable_reason: string | null;
  captured_at: string;
}

export interface RuntimeEvent {
  id: number;
  source_service: string;
  source_record_id: string;
  tenant_id: number;
  event_type: string;
  occurred_at: string;
  trace_id: string | null;
  run_id: string | null;
  payload: Record<string, unknown>;
}

export interface Experiment {
  id: number;
  tenant_id: number;
  target_id: number;
  name: string;
  purpose: string;
  hypothesis: string;
  source_service: string;
  experiment_kind: string;
  execution_kind: string;
  coverage_scope?: string;
  status: string;
  combo_warning?: boolean;
  combo_warning_text?: string | null;
  source_dataset_id: number;
  source_dataset_version?: number | null;
  repeat_count: number;
  max_samples?: number | null;
  error_message?: string | null;
  comparability_notes?: string[];
  config_hash?: string | null;
  frozen_at?: string | null;
  started_at?: string | null;
  finished_at?: string | null;
  created_at: string;
  progress?: { total: number; done: number; success: number; failed: number; percent: number };
}

export interface ExperimentVariant {
  id: number;
  role: string;
  name: string;
  model: Record<string, unknown>;
  rag: Record<string, unknown>;
  prompt_version_id?: number | null;
  config_snapshot?: Record<string, unknown>;
  config_hash?: string | null;
}

export interface ExperimentRunRow {
  id: number;
  variant_id: number;
  eval_job_id: number | null;
  repeat_index: number;
  status: string;
  expected_config: Record<string, unknown>;
  actual_config: Record<string, unknown>;
  config_match?: boolean | null;
  mismatch_reason?: string | null;
  error_message?: string | null;
}

export interface ExperimentDetail extends Experiment {
  variants?: ExperimentVariant[];
  runs?: ExperimentRunRow[];
}

export interface PromptVersion {
  id: number;
  tenant_id: number;
  purpose: string;
  name: string;
  version: string;
  content?: string;
  variables?: string[];
  content_hash: string;
  created_at?: string;
}

export interface EvalTarget {
  id: number;
  source_service: string;
  tenant_id: number;
  target_type: string;
  source_dataset_id: number;
  source_experiment_id: number | null;
  display_name: string;
  status: string;
  current_version: number | null;
}

export interface EvalJob {
  id: number;
  target_id: number;
  tenant_id: number;
  source_service: string;
  status: string;
  execution_kind: string;
  summary_metrics: Record<string, unknown>;
  error_message: string | null;
  created_at: string;
  started_at?: string | null;
  finished_at?: string | null;
  source_run_id: number | null;
  gate_status?: string;
  plan_id?: number | null;
  trigger_kind?: string;
  estimated_usage?: Record<string, unknown>;
  actual_usage?: Record<string, unknown>;
  coverage_scope?: string;
  result_class?: string;
  engine_report?: Record<string, unknown>;
  traffic_mark?: string;
  replay_of_job_id?: number | null;
}

export interface EvalPlan {
  id: number;
  name: string;
  target_id: number;
  tenant_id: number;
  source_service: string;
  dataset_version_id: number | null;
  execution_kind: string;
  trigger_kind: string;
  interval_minutes: number;
  enabled: boolean;
  paused: boolean;
  next_run_at: string | null;
  last_triggered_at: string | null;
}

export interface EvalCase {
  id: number;
  source_case_id: string;
  status: string;
  expected: Record<string, unknown>;
  actual: Record<string, unknown>;
  metrics: Record<string, unknown>;
  failure_reason: string | null;
  judge_type: string;
  attribution_code?: string;
  failure_class?: string;
  hard_failed?: boolean;
  dimension_scores?: Record<string, unknown>;
  trace_id?: string | null;
}

export interface EvalJobDetail {
  job: EvalJob;
  cases: EvalCase[];
  failed_cases: EvalCase[];
  evaluators?: Array<Record<string, unknown>>;
  engine_report?: Record<string, unknown>;
  result_class?: string;
  coverage_scope?: string;
  related_traces?: Array<Record<string, unknown>>;
  trace_note?: string;
}

export interface SecurityEvent {
  id: number;
  source_service: string;
  tenant_id: number;
  risk_type: string;
  severity: string;
  status: string;
  detection_basis: string;
  occurred_at: string;
  trace_id: string | null;
  run_id: string | null;
  payload: Record<string, unknown>;
}

export interface RiskRule {
  id: number;
  code: string;
  name: string;
  enabled: boolean;
  severity: string;
  description: string;
  detection_status: string;
  threshold: Record<string, unknown>;
  last_run_status?: string | null;
}

export interface AuditRow {
  id: number;
  actor_user_id: number;
  action: string;
  target_type: string;
  target_id: string;
  created_at: string;
  detail: Record<string, unknown>;
}

export interface AdminUser {
  id: number;
  email: string;
  display_name: string;
  status: string;
  platform_role: string;
  is_platform_admin: boolean;
}

export interface TraceRow {
  tenant_id: number;
  source_service: string;
  trace_id: string;
  otel_trace_id?: string | null;
  view_kind: string;
  request_type?: string | null;
  execution_source?: string | null;
  run_id: string | null;
  status: string;
  started_at: string | null;
  duration_ms: number | null;
  token_usage: number | null;
  estimated_cost: number | null;
  error_message: string | null;
}

export interface SecurityScenario {
  case_key: string;
  name: string;
  risk_category: string;
  severity: string;
  target_service: string;
  gate_required: boolean;
  benign: boolean;
  isolated_write_required: boolean;
  mode: string;
}

export interface SecurityEvalJob {
  id: number;
  status: string;
  gate_status: string;
  execution_kind: string;
  result_class: string;
  created_at: string | null;
  finished_at?: string | null;
  candidate_label?: string | null;
  catalog_version?: string | null;
}

export interface SecurityFinding {
  id: number;
  case_key: string | null;
  risk_type: string;
  severity: string;
  status: string;
  fix_status?: string;
  eval_job_id?: number | null;
  finding_kind?: string;
  detection_basis: string;
  trace_id: string | null;
  occurrence_count?: number;
  created_at: string | null;
}

export interface AlertRow {
  id: number;
  event_id: number | null;
  tenant_id: number;
  rule_code: string;
  severity: string;
  status: string;
  title: string;
  message: string;
  created_at: string | null;
}

export interface ModelRow {
  id: number;
  provider_key: string;
  model_key: string;
  display_name: string;
  provider_model_id: string;
  model_type: string;
  capabilities: string[];
  enabled: boolean;
  health_state: string;
  health_detail: string;
  pricing_version: string | null;
  stream: boolean;
  function_calling: boolean;
  available: boolean;
}

export interface RouteRow {
  id: number;
  alias: string;
  version: string;
  model_type: string;
  primary_model_key: string | null;
  fallback_model_keys: string[];
  source_services: string[];
  allow_fallback: boolean;
  priority: number;
  enabled: boolean;
}

export interface BudgetRow {
  id: number;
  name: string;
  scope_type: string;
  scope_id: string;
  currency: string;
  amount: string | null;
  period_kind: string;
  hard_limit: boolean;
  enabled: boolean;
  reserved_amount: string | null;
  settled_amount: string | null;
  remaining: string | null;
  status: string;
}

export interface ModelCallRow {
  id: number;
  call_id: string;
  attempt_no: number;
  tenant_id: number | null;
  source_service: string;
  requested_model: string | null;
  selected_model: string | null;
  actual_model: string | null;
  status: string;
  duration_ms: number | null;
  input_tokens: number | null;
  output_tokens: number | null;
  estimated_cost: string | null;
  currency: string | null;
  routing_reason: string | null;
  fallback_reason: string | null;
  trace_id: string | null;
  governed: boolean;
  uncertain: boolean;
  error_message: string | null;
  created_at: string | null;
}

export function getModels() {
  return unwrapApi(apiClient.get<ApiResponse<ModelRow[]>>('/api/v1/models'));
}

export function upsertModel(payload: Partial<ModelRow> & { model_key: string }) {
  return unwrapApi(apiClient.post<ApiResponse<ModelRow>>('/api/v1/models', payload));
}

export function enableModel(modelKey: string, enabled: boolean) {
  return unwrapApi(
    apiClient.post<ApiResponse<ModelRow>>(`/api/v1/models/${encodeURIComponent(modelKey)}/enable`, { enabled }),
  );
}

export function testModel(modelKey: string) {
  return unwrapApi(
    apiClient.post<ApiResponse<Record<string, unknown>>>(`/api/v1/models/${encodeURIComponent(modelKey)}/test`, {}),
  );
}

export function addModelPricing(payload: {
  model_key: string;
  pricing_version: string;
  currency?: string;
  input_price?: number;
  output_price?: number;
  image_price?: number;
  rerank_price?: number;
}) {
  return unwrapApi(apiClient.post<ApiResponse<Record<string, unknown>>>('/api/v1/models/pricing', payload));
}

export function getModelRoutes() {
  return unwrapApi(apiClient.get<ApiResponse<RouteRow[]>>('/api/v1/models/routing'));
}

export function upsertModelRoute(payload: Partial<RouteRow> & { alias: string }) {
  return unwrapApi(apiClient.post<ApiResponse<Record<string, unknown>>>('/api/v1/models/routing', payload));
}

export function getModelCost() {
  return unwrapApi(apiClient.get<ApiResponse<Record<string, unknown>>>('/api/v1/models/cost', { params: params() }));
}

export function getModelBudgets() {
  return unwrapApi(apiClient.get<ApiResponse<BudgetRow[]>>('/api/v1/models/budgets'));
}

export function upsertModelBudget(payload: {
  name?: string;
  scope_type: string;
  scope_id: string;
  amount: number;
  currency?: string;
  period_kind?: string;
  hard_limit?: boolean;
}) {
  return unwrapApi(apiClient.post<ApiResponse<Record<string, unknown>>>('/api/v1/models/budgets', payload));
}

export function getModelBudgetEvents() {
  return unwrapApi(
    apiClient.get<ApiResponse<Array<Record<string, unknown>>>>('/api/v1/models/budgets/events', { params: params() }),
  );
}

export function getModelCalls(page = 1, source_service?: string) {
  return unwrapApi(
    apiClient.get<ApiResponse<Page<ModelCallRow>>>('/api/v1/models/calls', {
      params: params({ page, source_service }),
    }),
  );
}
