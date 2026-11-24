// API contracts (mirrors backend/app/api/schemas/*). Keep in sync with the serializers.

export interface Page<T> {
  items: T[];
  total: number | null;
  page: number;
  per_page: number;
  next_page: number | null;
}

export interface Me {
  id: string;
  username: string;
  full_name: string | null;
  email: string | null;
  avatar_url: string | null;
  role: string;
  role_display_name: string;
  permissions: string[];
  organization_id: string;
  auth_method?: "gitlab" | "local";
  has_password?: boolean;
  organization_name?: string | null;
  preferences: Record<string, unknown>;
  gitlab_accounts: { instance_id: string; instance_name: string; gitlab_username: string; scopes: string[]; token_expires_at: string | null; connected_at: string }[];
}

export interface AuthOptions {
  local_login_enabled: boolean;
  gitlab_login_enabled: boolean;
}

export interface PublicInstance {
  id: string;
  name: string;
  base_url: string;
  is_primary: boolean;
  oauth_configured: boolean;
}

export type TaskStatus =
  | "draft" | "queued" | "initializing" | "analyzing" | "planning" | "awaiting_approval" | "coding" | "testing"
  | "reviewing" | "fixing" | "awaiting_mr_approval" | "creating_mr" | "completed" | "failed" | "cancelled";

export type StageStatus = "pending" | "running" | "awaiting" | "completed" | "failed" | "skipped";

export interface Stage {
  key: string;
  label: string;
  status: StageStatus;
  started_at?: string;
  completed_at?: string;
  iteration?: number;
  detail?: string;
}

export interface ProjectRef {
  id: string;
  gitlab_project_id: number;
  name: string;
  path_with_namespace: string;
  web_url?: string | null;
}

export interface Approval {
  id: string;
  task_id: string;
  approval_type: "implementation_plan" | "code_modification" | "sensitive_command" | "high_risk_change" | "merge_request" | "intervention";
  status: "pending" | "approved" | "rejected" | "changes_requested" | "expired";
  title: string;
  priority: string;
  payload: Record<string, unknown>;
  comments: string | null;
  decision: Record<string, unknown> | null;
  requested_at: string;
  resolved_at: string | null;
  requested_by: string | null;
  task?: { id: string; title: string; status: TaskStatus; project: string; issue_iid: number | null };
}

export interface MergeRequestInfo {
  id: string;
  iid: number;
  title: string;
  web_url: string;
  state: string;
  source_branch: string;
  target_branch: string;
  labels: string[];
  description: string;
  commit_sha: string | null;
  created_at: string;
}

export interface Task {
  id: string;
  title: string;
  description: string;
  task_type: string;
  execution_mode: string;
  status: TaskStatus;
  progress: number;
  current_stage: string | null;
  current_agent: string | null;
  project: ProjectRef;
  issue: { iid: number; title: string | null; web_url: string | null } | null;
  base_branch: string;
  working_branch: string | null;
  expected_outcome: string | null;
  additional_instructions: string | null;
  acceptance_criteria: string[];
  settings: Record<string, unknown>;
  summary: string | null;
  error: { code: string; message: string; retryable?: boolean; stage?: string } | null;
  stages: Stage[];
  tokens: { input: number; output: number; budget: number | null };
  coding_iterations: number;
  cancel_requested: boolean;
  created_by: string | null;
  user_id: string;
  created_at: string;
  updated_at: string;
  queued_at: string | null;
  execution_started_at: string | null;
  execution_completed_at: string | null;
  last_event_sequence: number;
  pending_approval: Approval | null;
  merge_request: MergeRequestInfo | null;
}

export interface TaskRow {
  id: string;
  title: string;
  task_type: string;
  status: TaskStatus;
  progress: number;
  execution_mode: string;
  current_agent: string | null;
  current_stage: string | null;
  project: Omit<ProjectRef, "web_url">;
  issue_iid: number | null;
  created_by: string | null;
  created_at: string;
  updated_at: string;
}

export interface TaskEvent {
  id: string;
  sequence: number;
  task_id: string;
  event: string;
  level: "debug" | "info" | "warning" | "error";
  agent: string | null;
  stage: string | null;
  message: string;
  data: Record<string, unknown>;
  timestamp: string;
  task_title?: string | null;
  project?: string | null;
  actor?: string | null;
}

export interface PlanStep {
  step: number;
  description: string;
  files: string[];
  expected_result: string;
}

export interface ImplementationPlan {
  summary: string;
  steps: PlanStep[];
  risks: string[];
  acceptance_criteria: string[];
  test_strategy: string;
}

export interface PlanResponse {
  plan: ImplementationPlan | null;
  version: number | null;
  versions: { version: number; updated_at: string }[];
  approvals: Approval[];
}

export interface ChangeFile {
  id: string;
  iteration: number;
  file_path: string;
  change_type: "added" | "modified" | "deleted";
  additions: number;
  deletions: number;
  explanation: string | null;
  original_content?: string | null;
  new_content?: string | null;
  diff?: string;
}

export interface ChangesResponse {
  iterations: number[];
  iteration: number | null;
  files: ChangeFile[];
  totals: { files: number; additions: number; deletions: number };
}

export interface TestCase {
  name: string;
  classname?: string | null;
  status: string;
  duration_ms: number;
  message?: string | null;
  details?: string | null;
}

export interface TestRun {
  id: string;
  iteration: number;
  profile: string;
  command: string;
  kind: string;
  status: string;
  exit_code: number | null;
  total: number;
  passed: number;
  failed: number;
  skipped: number;
  duration_ms: number;
  output: string;
  cases: TestCase[];
  analysis: { summary?: string; failures?: { check: string; cause: string; suggested_fix?: string; files?: string[] }[]; recommended_next_action?: string } | null;
  created_at: string;
}

export type Severity = "critical" | "high" | "medium" | "low" | "info";

export interface ReviewFinding {
  id: string;
  severity: Severity;
  category: string;
  confirmed: boolean;
  file_path: string | null;
  line_number: number | null;
  title: string;
  description: string;
  evidence: string | null;
  recommendation: string | null;
}

export interface ReviewResponse {
  latest: {
    id: string;
    iteration: number;
    status: string;
    summary: string;
    counts: Record<Severity | "total", number>;
    findings: ReviewFinding[];
    created_at: string;
  } | null;
  history: { iteration: number; status: string; findings_count: number; created_at: string }[];
}

export interface AgentExecution {
  id: string;
  agent: string;
  stage: string;
  iteration: number;
  model: string | null;
  prompt_version: number | null;
  status: string;
  tokens_input: number;
  tokens_output: number;
  duration_ms: number | null;
  retry_count: number;
  error: string | null;
  started_at: string;
  completed_at: string | null;
}

export interface Artifact<T = Record<string, unknown>> {
  kind: string;
  iteration: number;
  content: T;
  updated_at: string;
}

export interface Project {
  gitlab_project_id: number;
  id: string | null;
  name: string;
  path_with_namespace: string;
  namespace: string | null;
  description: string | null;
  visibility: string | null;
  default_branch: string | null;
  last_activity_at: string | null;
  web_url: string | null;
  avatar_url: string | null;
  access_level: number;
  access_level_name: string;
  favorite: boolean;
  pinned: boolean;
  tasks?: ProjectTaskStats | null;
  status?: ProjectStatus;
}

export type ProjectStatus = "active" | "needs_approval" | "idle" | "not_started";

export interface ProjectTaskStats {
  total: number;
  active: number;
  awaiting_approval: number;
  completed: number;
  failed: number;
  success_rate: number | null;
  last_task_at: string | null;
}

export interface WorkspaceProject {
  id: string;
  gitlab_project_id: number;
  name: string;
  path_with_namespace: string;
  description: string | null;
  default_branch: string | null;
  web_url: string | null;
  avatar_url: string | null;
  favorite: boolean;
  pinned: boolean;
  tasks: ProjectTaskStats | null;
  status: ProjectStatus;
  last_activity_at: string | null;
}

export interface WorkspaceProjects {
  items: WorkspaceProject[];
  counts: Record<"all" | ProjectStatus, number>;
}

export type AgentStatus = "healthy" | "busy" | "offline";

export interface AgentCurrentTask {
  task_id: string;
  title: string;
  project: string;
  stage: string | null;
  iteration: number;
  progress: number;
  status: TaskStatus;
  started_at: string;
}

export interface AgentStats {
  executions: number;
  completed: number;
  failed: number;
  tasks_completed: number;
  success_rate: number | null;
  avg_duration_ms: number | null;
  tokens: number;
  last_active_at: string | null;
  daily: number[];
}

export interface AgentSummary {
  id: string;
  name: string;
  display_name: string;
  description: string | null;
  enabled: boolean;
  status: AgentStatus;
  model: string | null;
  model_profile: string | null;
  uses_llm: boolean;
  current_tasks: AgentCurrentTask[];
  stats: AgentStats;
}

export interface AgentDetail extends AgentSummary {
  configuration: {
    max_iterations: number;
    max_tokens: number | null;
    timeout_seconds: number;
    retry_limit: number;
    allowed_tools: string[];
    required_approval: boolean;
    active_prompt_version: number | null;
    model_profile_id: string | null;
    settings: Record<string, unknown>;
  };
  recent_executions: {
    id: string; task_id: string; task_title: string; project: string; stage: string | null; iteration: number;
    status: string; model: string | null; tokens: number; duration_ms: number; error: string | null; started_at: string;
  }[];
}

export interface Issue {
  iid: number;
  title: string;
  state: string;
  labels: string[];
  author: string | null;
  web_url: string;
  created_at: string;
  updated_at?: string;
  description?: string | null;
  comments?: { id: number; author: string | null; body: string; created_at: string }[];
}

export interface DashboardSummary {
  metrics: { total_tasks: number; active_tasks: number; awaiting_approval: number; completed: number; failed: number; merge_requests: number; success_rate: number | null };
  recent_tasks: TaskRow[];
  active_executions: TaskRow[];
  pending_approvals: Approval[];
  recent_activity: TaskEvent[];
  project_activity: { project: string; total: number; completed: number; failed?: number; active?: number }[];
  period: DashboardPeriod;
  period_metrics: {
    tasks_created: number;
    tasks_completed: number;
    avg_completion_seconds: number | null;
    merge_requests: number;
    trends: Record<"tasks_created" | "tasks_completed" | "avg_completion_seconds" | "merge_requests", number | null>;
  };
  series: { date: string; completed: number; previous: number }[];
  agent_status: Record<AgentStatus, number>;
}

export type DashboardPeriod = "7d" | "30d" | "90d";

export interface EffectivePolicy {
  workflow: Record<string, unknown> & { mandatory: string[]; max_coding_iterations: number; allowed_execution_modes: string[]; default_execution_mode?: string };
  available_execution_modes: string[];
  locked: string[];
  security: { protected_branch_patterns: string[]; network_access_policy: string };
}

// ------------------------------------------------------------------ repository intelligence
export interface IndexRunStats {
  phase?: string; files_total?: number; files_processed?: number; files_added?: number; files_changed?: number;
  files_removed?: number; files_unchanged?: number; chunks_embedded?: number; embedding_tokens?: number;
  status?: "ready" | "disabled" | "failed"; reason?: string | null; duration_ms?: number; commit_sha?: string;
}

export interface IndexRun {
  id: string; branch: string; status: "pending" | "running" | "completed" | "up_to_date" | "failed";
  mode: "incremental" | "full"; trigger: "manual" | "auto"; commit_sha: string | null; previous_commit_sha: string | null;
  file_count: number; symbol_count: number; chunk_count: number; embedding_model: string | null; error: string | null;
  stats: IndexRunStats; triggered_by: string | null; created_at: string | null; started_at: string | null; completed_at: string | null;
}

export interface IndexStatus {
  available: boolean; enabled: boolean; branch: string; indexed_branches: string[];
  semantic: { enabled: boolean; model: string | null; reason: string | null };
  auto_refresh_minutes: number; current: IndexRun | null; latest: IndexRun | null; indexed: IndexRun | null;
}

export type SearchMode = "hybrid" | "semantic" | "keyword" | "exact" | "symbol" | "file";

export interface SearchHit {
  path: string; start_line: number; end_line: number; language: string | null; chunk_type: string | null;
  symbol_name: string | null; snippet: string; score: number; sources: string[]; kind: "chunk" | "symbol" | "file"; snippet_start_line: number;
}

export interface SearchResponse { branch: string; commit_sha: string; indexed_at: string; mode: SearchMode; semantic_enabled: boolean; items: SearchHit[] }

export interface FileDependencies { branch: string; commit_sha: string; path: string; imports: { module: string; path: string }[]; external: string[]; imported_by: string[] }

export interface RepoSummaryData {
  files: number; symbols: number; chunks: number; languages: { language: string; files: number; lines: number }[];
  roles: Record<string, number>; symbol_kinds: Record<string, number>; top_directories: Record<string, number>;
  frameworks: string[]; manifests: string[]; test_files: number; dependencies: Record<string, number>;
  api_endpoints: { count: number; items: { method: string; path: string; line: number; file: string }[] };
  data_models: { count: number; items: { name: string; line: number; file: string }[] };
}

export interface RepositorySummary {
  available: boolean; branch: string; message: string | null;
  index: { commit_sha: string; completed_at: string; summary: RepoSummaryData } | null;
  analysis: { branch: string; task_id: string; content: Record<string, unknown>; generated_at: string } | null;
}

export interface IndexingSettings {
  enabled: boolean; embedding_model_profile_id: string | null; embedding_batch_size: number; chunk_max_lines: number;
  chunk_overlap_lines: number; max_files: number; exclude_patterns: string[]; auto_refresh_minutes: number;
}
