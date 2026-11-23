import type { BadgeTone } from "@/components/ui/badge";
import type { Severity, StageStatus, TaskStatus } from "@/lib/types";

export const TASK_STATUS: Record<TaskStatus, { label: string; tone: BadgeTone; live?: boolean }> = {
  draft: { label: "Draft", tone: "neutral" },
  queued: { label: "Queued", tone: "neutral", live: true },
  initializing: { label: "Initializing", tone: "info", live: true },
  analyzing: { label: "Analyzing", tone: "info", live: true },
  planning: { label: "Planning", tone: "info", live: true },
  awaiting_approval: { label: "Awaiting approval", tone: "warning" },
  coding: { label: "Coding", tone: "primary", live: true },
  testing: { label: "Testing", tone: "primary", live: true },
  reviewing: { label: "Reviewing", tone: "primary", live: true },
  fixing: { label: "Fixing", tone: "primary", live: true },
  awaiting_mr_approval: { label: "Awaiting MR approval", tone: "warning" },
  creating_mr: { label: "Creating MR", tone: "primary", live: true },
  completed: { label: "Completed", tone: "success" },
  failed: { label: "Failed", tone: "danger" },
  cancelled: { label: "Cancelled", tone: "neutral" },
};

export const ACTIVE_STATUSES = new Set<TaskStatus>([
  "queued", "initializing", "analyzing", "planning", "awaiting_approval", "coding", "testing", "reviewing", "fixing",
  "awaiting_mr_approval", "creating_mr",
]);

export const isLive = (s: TaskStatus) => Boolean(TASK_STATUS[s]?.live);
export const isWaiting = (s: TaskStatus) => s === "awaiting_approval" || s === "awaiting_mr_approval";

export const STAGE_TONE: Record<StageStatus, string> = {
  pending: "text-muted-foreground",
  running: "text-primary",
  awaiting: "text-warning",
  completed: "text-success",
  failed: "text-danger",
  skipped: "text-muted-foreground",
};

export const SEVERITY: Record<Severity, { label: string; tone: BadgeTone; rank: number }> = {
  critical: { label: "Critical", tone: "danger", rank: 4 },
  high: { label: "High", tone: "danger", rank: 3 },
  medium: { label: "Medium", tone: "warning", rank: 2 },
  low: { label: "Low", tone: "info", rank: 1 },
  info: { label: "Info", tone: "neutral", rank: 0 },
};

export const APPROVAL_LABEL: Record<string, string> = {
  implementation_plan: "Implementation plan",
  code_modification: "Repository modification",
  sensitive_command: "Sensitive command",
  high_risk_change: "High-risk change",
  merge_request: "Merge request",
  intervention: "Human intervention",
};

export const AGENT_LABEL: Record<string, string> = {
  repository_analyzer: "Repository Analyzer",
  issue_investigator: "Issue Investigator",
  architecture_agent: "Architecture Agent",
  planning_agent: "Planning Agent",
  coding_agent: "Coding Agent",
  testing_agent: "Testing Agent",
  review_agent: "Review Agent",
  gitlab_agent: "GitLab Agent",
};

export const TASK_TYPE_LABEL: Record<string, string> = {
  bug_fix: "Bug fix",
  feature: "Feature",
  refactoring: "Refactoring",
  test_generation: "Test generation",
  documentation: "Documentation",
  security: "Security fix",
  performance: "Performance",
  custom: "Custom",
};
