export interface ToolRun {id:number;message_id:number;tool_call_id:string;tool_name:string;agent_task_id?:string|null;status:string;duration_ms:number|null;input_summary:string|null;output_summary:string|null;error_code:number|null;created_at:string;completed_at:string|null}
export interface Evidence {citation_id:string;source_type:'ERP'|'KNOWLEDGE';resource_type:string;resource_id:string|null;knowledge_base_id:number|null;document_id:number|null;chunk_id:number|null;title:string;excerpt:string|null;source_version:number|null;metadata:Record<string,unknown>;observed_at:string;access_status:'ACTIVE'|'STALE'|'FORBIDDEN'|'MISSING'|'UNAVAILABLE';source_agent?:string|null;agent_task_id?:string|null}
export interface AgentTaskRun {agent_name:string;task_id:string;status:string;duration_ms:number|null;model_calls:number;tool_calls:number;evidence_count:number;error_code:number|null}
export interface AgentRun {
  id: number | string
  graph_type: string
  status: string
  route_reason: string | null
  total_duration_ms: number | null
  tasks: AgentTaskRun[]
  request_id?: string | null
  business_task_id?: number | null
  model_calls?: number | null
  tool_calls?: number | null
  graph_steps?: number | null
  retry_attempts?: number | null
  agent_delegations?: number | null
  max_model_calls?: number | null
  max_tool_calls?: number | null
  prompt_tokens?: number | null
  completion_tokens?: number | null
  tokens_source?: string | null
  stop_reason?: string | null
  loop_kind?: string | null
  deadline_at?: string | null
  interrupt_reason?: string | null
  error_code?: number | null
  execution_source?: string | null
}
export interface SkillRunSummary {id:number;skill_id:number;skill_key:string;skill_name:string;skill_version:number;status:string;selection_method:string|null;selection_reason?:string|null;plan_id?:number|null;plan_step_key?:string|null;missing_fields?:string[];loaded_resources:string[];safe_error:string|null}
export interface BusinessTask {
  id: number
  status: string
  goal: string
  task_type: string
  version: number
  missing_params?: string[]
  confirmed_params?: Record<string, unknown>
  entity_refs?: Array<Record<string, unknown>>
  expires_at?: string | null
  created_at: string
  updated_at: string
}
export interface TaskCandidate {
  id: number
  status: string
  goal: string
  task_type: string
  version: number
}
export interface ContextDebug {
  schema_version?: string
  business_task_id?: number | null
  task_version?: number | null
  task_relation?: string | null
  task_status?: string | null
  task_type?: string
  history_message_count?: number
  loaded_message_ids?: number[]
  sources?: string[]
  summary_used?: boolean
  summary_version?: number | null
  query_rewrite?: {
    triggered?: boolean
    reason?: string
    target?: string
    has_rewrite?: boolean
    used_query?: string
    original_query?: string
    model?: string | null
    latency_ms?: number | null
  }
  token?: {
    window?: number
    used?: number
    remaining?: number
    method?: string
    trim_steps?: string[]
  }
  trim_reasons?: Array<Record<string, unknown>>
  used_memory_ids?: number[]
  used_memory_versions?: number[]
  memory_count?: number
  stage?: string
}
export interface IntentStatus {
  resolution_id?: string
  status_text?: string
  decision?: string
  intents?: string[]
  problem_types?: string[]
  missing_slots?: string[]
  pending?: boolean
  clarification?: string | null
  agents?: string[]
  skills?: string[]
  mode?: string
  relation?: string
  business_task_id?: number | null
  candidates?: TaskCandidate[]
}
export type ConnectionState = 'CONNECTING' | 'CONNECTED' | 'RECONNECTING' | 'RECONNECT_FAILED' | 'DISCONNECTED' | 'WAITING_TOO_LONG'
export interface Message {
  id: number
  role: string
  content: string
  status: string
  request_id: string
  retry_of_message_id?: number | null
  business_task_id?: number | null
  created_at: string
  updated_at: string
  tool_runs: ToolRun[]
  evidences: Evidence[]
  agent_runs?: AgentRun[]
  skill_runs?: SkillRunSummary[]
  analysis_status?: string
  intent_status?: IntentStatus | null
  last_event_seq?: number
  snapshot_event_seq?: number
  live?: boolean
  interrupt_reason?: string | null
  can_retry?: boolean
  retry_denied_reason?: string | null
  can_reconnect?: boolean
  can_cancel?: boolean
  debug_execution?: boolean
  context_debug?: ContextDebug | null
  connection_state?: ConnectionState
  connection_attempt?: number
  connection_max_attempts?: number
  feedback?: MessageFeedback | null
}
export interface MessageFeedback {
  id: number
  conversation_id: number
  message_id: number
  rating: 'UP' | 'DOWN' | string
  reason?: string | null
  comment?: string
  expected_answer?: string
  created_at: string
  updated_at: string
}
export interface Conversation {id:number;title:string;status:string;created_at:string;updated_at:string;active_task_id?:number|null}
export interface ConversationDetail extends Conversation {
  messages: Message[]
  tasks?: BusinessTask[]
  active_task?: BusinessTask | null
}
export interface ConversationList {items:Conversation[];total:number;page:number;page_size:number}
export interface StreamEvent {event:string;data:Record<string,unknown>}
export type ActionType = 'PURCHASE_ORDER_CREATE'|'SALES_ORDER_CREATE'|'INVENTORY_TRANSFER_CREATE';
export interface ProposalValidation {status:'VALID'|'INVALID'|'UNAVAILABLE';revision:number;errors:Array<{code:string;message:string;field?:string}>;warnings:Array<{code:string;message:string;field?:string}>;missing_fields:string[];preview_data:Record<string,unknown>;resource_versions:Record<string,unknown>;validated_at:string;expires_at:string}
export interface ActionProposal {id:number;conversation_id:number;source_message_id:number|null;action_type:ActionType;schema_version:number;status:'DRAFT'|'NEEDS_INPUT'|'READY'|'STALE'|'CANCELLED'|'EXPIRED';current_revision:number;payload:Record<string,unknown>;editable_fields:string[];validation:ProposalValidation|null;expires_at:string;created_at:string;updated_at:string}
export interface ActionProposalList {items:ActionProposal[];total:number;page:number;page_size:number}
export interface ProposalRevision {revision:number;payload:Record<string,unknown>;editor_user_id:number;created_at:string}
export interface CurrentIdentity {user_id:number;tenant_id:number;member_id:number;is_owner:boolean;roles:string[];permissions:string[];authz_version:number}
export type ExecutionStatus = 'PENDING_CONFIRMATION'|'WAITING_APPROVAL'|'APPROVED'|'EXECUTING'|'SUCCEEDED'|'FAILED'|'UNKNOWN'|'RECONCILING'|'REJECTED'|'CANCELLED'|'EXPIRED';
export interface ConfirmationTicket {execution_id:number;confirmation_nonce:string;expires_at:string;requires_approval:boolean;risk_level:string;proposal_revision:number;payload_hash:string}
export interface ActionExecution {id:number;proposal_id:number;proposal_revision:number;action_type:ActionType;status:ExecutionStatus;risk_level:string;approval_id:number|null;erp_resource_type:string|null;erp_resource_id:number|null;erp_resource_no:string|null;error_code:string|null;started_at:string|null;completed_at:string|null;created_at:string;updated_at:string}
export interface ActionExecutionList {items:ActionExecution[];total:number;page:number;page_size:number}
export interface ActionApproval {id:number;proposal_id:number;proposal_revision:number;execution_id:number;applicant_user_id:number;approver_user_id:number|null;status:string;decision:string|null;decision_reason:string|null;requested_at:string;decided_at:string|null;expires_at:string}
export interface ActionApprovalList {items:ActionApproval[];total:number;page:number;page_size:number}
export interface ActionAuditEvent {id:number;actor_user_id:number|null;event_type:string;outcome:string;details:Record<string,unknown>;created_at:string}
export type WorkflowType='INVENTORY_REPLENISHMENT_WORKFLOW'|'SALES_ORDER_REVIEW_WORKFLOW';
export interface WorkflowStep {id:number;step_key:string;step_type:string;status:string;attempt_count:number;started_at:string|null;completed_at:string|null;error_code:string|null;safe_result_summary:Record<string,unknown>}
export interface WorkflowEvent {id:number;event_type:string;event_data:Record<string,unknown>;created_at:string}
export interface Workflow {id:number;workflow_type:WorkflowType;schema_version:number;status:string;current_step:string;input_snapshot:Record<string,unknown>;result_summary:Record<string,unknown>;proposal_id:number|null;execution_id:number|null;created_at:string;updated_at:string;completed_at:string|null}
export interface WorkflowDetail extends Workflow {steps:WorkflowStep[];events:WorkflowEvent[]}
export interface WorkflowList {items:Workflow[];total:number;page:number;page_size:number}
export interface ModelStatus {state:'available'|'mock'|'unconfigured'|'unavailable';provider:string;model:string|null;detail:string|null}
