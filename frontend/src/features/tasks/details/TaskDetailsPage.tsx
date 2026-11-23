import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Activity, AlertTriangle, Bot, ChevronRight, ClipboardList, Copy, ExternalLink, FileDiff, FlaskConical, GitBranch, GitMerge,
  Hand, LayoutGrid, RotateCcw, ShieldCheck, Square, Timer,
} from "lucide-react";
import { lazy, Suspense, useEffect, useState } from "react";
import { Link, useParams, useSearchParams } from "react-router-dom";
import { Page } from "@/components/layout/AppShell";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent } from "@/components/ui/dialog";
import { ErrorState, ProgressBar, Skeleton } from "@/components/ui/feedback";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { ApprovalActions } from "@/features/approvals/ApprovalActions";
import { usePermissions } from "@/hooks/useAuth";
import { taskKeys, useTaskEventStream } from "@/hooks/useTaskEventStream";
import { get, post } from "@/lib/api";
import { ACTIVE_STATUSES, APPROVAL_LABEL, TASK_TYPE_LABEL, isLive } from "@/lib/status";
import type { Task, TaskEvent } from "@/lib/types";
import { elapsed, formatDuration, timeAgo } from "@/lib/utils";
import { ModeBadge, StatusBadge } from "../components";
import { AgentsTab } from "./AgentsTab";
import { ExecutionPanel } from "./ExecutionPanel";
import { LogsTab } from "./LogsTab";
import { OverviewTab } from "./OverviewTab";
import { PlanTab } from "./PlanTab";
import { ReviewTab } from "./ReviewTab";
import { TestsTab } from "./TestsTab";
import { WorkflowTimeline } from "./WorkflowTimeline";

const ChangesTab = lazy(() => import("./ChangesTab"));

const STAGE_TAB: Record<string, string> = {
  repository_analysis: "overview", issue_investigation: "overview", architecture: "overview", planning: "plan",
  plan_approval: "plan", branch: "logs", coding: "changes", testing: "tests", review: "review", mr_approval: "changes",
  merge_request: "overview",
};

const APPROVAL_TAB: Record<string, string> = {
  implementation_plan: "plan", high_risk_change: "changes", merge_request: "changes", intervention: "tests",
  sensitive_command: "tests", code_modification: "plan",
};

function useNow(active: boolean) {
  const [now, setNow] = useState(Date.now());
  useEffect(() => {
    if (!active) return;
    const t = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(t);
  }, [active]);
  return now;
}

function CopyChip({ text }: { text: string }) {
  const [copied, setCopied] = useState(false);
  return (
    <button
      onClick={() => { void navigator.clipboard?.writeText(text); setCopied(true); window.setTimeout(() => setCopied(false), 1200); }}
      className="inline-flex items-center gap-1 rounded bg-muted px-1.5 py-0.5 font-mono text-xs hover:bg-slate-200" title="Copy branch name"
    >
      {text}<Copy className="size-3 text-muted-foreground" />{copied && <span className="text-success">copied</span>}
    </button>
  );
}

function ApprovalBanner({ task, onOpen }: { task: Task; onOpen: (tab: string) => void }) {
  const a = task.pending_approval;
  if (!a) return null;
  const tab = APPROVAL_TAB[a.approval_type] ?? "overview";
  const payload = a.payload as Record<string, unknown>;
  return (
    <div className="flex flex-wrap items-center gap-4 rounded-lg border border-warning/40 bg-warning-soft px-4 py-3" role="status">
      <div className="flex size-9 shrink-0 items-center justify-center rounded-full bg-warning/15"><Hand className="size-5 text-warning" /></div>
      <div className="min-w-0 flex-1">
        <div className="flex flex-wrap items-center gap-2">
          <span className="font-semibold">{a.title}</span>
          <Badge tone="warning">{APPROVAL_LABEL[a.approval_type] ?? a.approval_type}</Badge>
          {a.priority === "high" && <Badge tone="danger">High priority</Badge>}
        </div>
        <div className="mt-0.5 text-xs text-muted-foreground">
          Requested {timeAgo(a.requested_at)} · the workflow is paused (checkpoint saved) until a decision is made.
          {typeof payload.reason === "string" ? ` Reason: ${payload.reason}.` : ""}
        </div>
      </div>
      <Button size="sm" variant="ghost" onClick={() => onOpen(tab)}>Review details <ChevronRight /></Button>
      {a.approval_type !== "implementation_plan" && <ApprovalActions approval={a} size="sm" compact />}
      {a.approval_type === "implementation_plan" && <Button size="sm" variant="primary" onClick={() => onOpen("plan")}>Review plan</Button>}
    </div>
  );
}

export default function TaskDetailsPage() {
  const { taskId = "" } = useParams();
  const qc = useQueryClient();
  const { has, me } = usePermissions();
  const [params, setParams] = useSearchParams();
  const tab = params.get("tab") ?? "overview";
  const setTab = (t: string) => setParams((p) => { p.set("tab", t); return p; }, { replace: true });
  const [selectedStage, setSelectedStage] = useState<string | null>(null);
  const [focus, setFocus] = useState<{ path: string; line?: number | null } | null>(null);
  const [confirmCancel, setConfirmCancel] = useState(false);

  const taskQuery = useQuery({ queryKey: taskKeys.task(taskId), queryFn: () => get<Task>(`/tasks/${taskId}`) });
  const task = taskQuery.data;
  const eventsQuery = useQuery({ queryKey: taskKeys.events(taskId), queryFn: () => get<TaskEvent[]>(`/tasks/${taskId}/events`), staleTime: Infinity });
  const active = task ? ACTIVE_STATUSES.has(task.status) : false;
  const stream = useTaskEventStream(taskId, Boolean(task) && eventsQuery.isSuccess && active);
  const now = useNow(active);

  const cancel = useMutation({ mutationFn: () => post(`/tasks/${taskId}/cancel`), onSuccess: () => { setConfirmCancel(false); void qc.invalidateQueries({ queryKey: taskKeys.task(taskId) }); } });
  const retry = useMutation({ mutationFn: () => post(`/tasks/${taskId}/retry`), onSuccess: () => void qc.invalidateQueries({ queryKey: taskKeys.task(taskId) }) });

  if (taskQuery.isLoading) return <Page><Skeleton className="mb-4 h-24" /><div className="grid gap-5 lg:grid-cols-[300px_1fr]"><Skeleton className="h-[480px]" /><Skeleton className="h-[480px]" /></div></Page>;
  if (taskQuery.error || !task) return <Page><ErrorState error={taskQuery.error ?? new Error("Task not found")} retry={() => void taskQuery.refetch()} /></Page>;

  const events = eventsQuery.data ?? [];
  const canCancel = has("tasks.cancel") && active && !task.cancel_requested && (task.user_id === me?.id || has("tasks.view_all"));
  const canRetry = task.status === "failed" && (task.user_id === me?.id || has("tasks.view_all"));
  const runMs = elapsed(task.execution_started_at, task.execution_completed_at);
  void now;

  return (
    <div className="min-h-full">
      {/* sticky header */}
      <div className="sticky top-0 z-20 border-b bg-card/95 backdrop-blur">
        <div className="mx-auto max-w-[1440px] px-6 py-4 lg:px-8">
          <div className="mb-1.5 flex items-center gap-1.5 text-xs text-muted-foreground">
            <Link to="/tasks" className="hover:text-foreground">Tasks</Link><ChevronRight className="size-3" />
            <Link to={`/projects/${task.project.gitlab_project_id}`} className="hover:text-foreground">{task.project.path_with_namespace}</Link>
            {task.issue && (<><ChevronRight className="size-3" />{task.issue.web_url ? <a href={task.issue.web_url} target="_blank" rel="noreferrer" className="hover:text-foreground">Issue #{task.issue.iid}</a> : <span>Issue #{task.issue.iid}</span>}</>)}
          </div>
          <div className="flex flex-wrap items-start justify-between gap-4">
            <div className="min-w-0">
              <div className="flex flex-wrap items-center gap-2.5">
                <h1 className="truncate text-xl font-bold tracking-tight">{task.title}</h1>
                <StatusBadge status={task.status} />
                <ModeBadge mode={task.execution_mode} />
                <Badge tone="outline">{TASK_TYPE_LABEL[task.task_type] ?? task.task_type}</Badge>
              </div>
              <div className="mt-2 flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-muted-foreground">
                <span className="inline-flex items-center gap-1.5"><GitBranch className="size-3.5" /><CopyChip text={task.base_branch} />
                  {task.working_branch && <><span>→</span><CopyChip text={task.working_branch} /></>}
                </span>
                <span className="inline-flex items-center gap-1"><Timer className="size-3.5" /><span className="font-mono">{formatDuration(runMs)}</span></span>
                <span>by {task.created_by ?? "—"} · {timeAgo(task.created_at)}</span>
                {active && (
                  <span className="inline-flex items-center gap-1.5">
                    <span className={`size-1.5 rounded-full ${stream === "live" ? "bg-success" : "bg-warning animate-pulse-dot"}`} />
                    {stream === "live" ? "Live" : stream === "reconnecting" ? "Reconnecting…" : "Connecting…"}
                  </span>
                )}
                {task.cancel_requested && active && <span className="text-warning">Cancellation requested…</span>}
              </div>
            </div>
            <div className="flex items-center gap-2">
              {task.merge_request && (
                <Button asChild variant="primary" size="sm">
                  <a href={task.merge_request.web_url} target="_blank" rel="noreferrer"><GitMerge /> MR !{task.merge_request.iid} <ExternalLink /></a>
                </Button>
              )}
              {canRetry && <Button size="sm" onClick={() => retry.mutate()} loading={retry.isPending}><RotateCcw /> Retry from checkpoint</Button>}
              {canCancel && <Button size="sm" variant="danger-outline" onClick={() => setConfirmCancel(true)}><Square /> Cancel</Button>}
            </div>
          </div>
          <ProgressBar value={task.progress} tone={task.status === "failed" ? "danger" : task.status === "completed" ? "success" : "primary"} className="mt-3 h-1" />
        </div>
      </div>

      <Page className="space-y-5">
        {retry.error && <ErrorState error={retry.error} />}
        <ApprovalBanner task={task} onOpen={setTab} />
        {task.status === "failed" && task.error && !task.pending_approval && tab !== "overview" && (
          <div className="flex items-center gap-2 rounded-md bg-danger-soft px-3 py-2 text-sm text-danger"><AlertTriangle className="size-4" />{task.error.message}</div>
        )}

        <div className="grid items-start gap-5 lg:grid-cols-[300px_minmax(0,1fr)]">
          <div className="space-y-5 lg:sticky lg:top-[150px]">
            <WorkflowTimeline task={task} selected={selectedStage} onSelect={(s) => { setSelectedStage(s); setTab(STAGE_TAB[s] ?? "overview"); }} />
            <ExecutionPanel task={task} now={now} />
          </div>

          <Tabs value={tab} onValueChange={setTab}>
            <TabsList>
              <TabsTrigger value="overview"><LayoutGrid />Overview</TabsTrigger>
              <TabsTrigger value="plan"><ClipboardList />Plan{task.pending_approval?.approval_type === "implementation_plan" && <span className="size-1.5 rounded-full bg-warning" />}</TabsTrigger>
              <TabsTrigger value="changes"><FileDiff />Changes</TabsTrigger>
              <TabsTrigger value="tests"><FlaskConical />Tests</TabsTrigger>
              <TabsTrigger value="review"><ShieldCheck />Review</TabsTrigger>
              <TabsTrigger value="agents"><Bot />Agents</TabsTrigger>
              <TabsTrigger value="logs"><Activity />Logs{isLive(task.status) && <span className="size-1.5 animate-pulse-dot rounded-full bg-primary" />}</TabsTrigger>
            </TabsList>
            <TabsContent value="overview"><OverviewTab task={task} events={events} /></TabsContent>
            <TabsContent value="plan"><PlanTab task={task} /></TabsContent>
            <TabsContent value="changes">
              <Suspense fallback={<Skeleton className="h-[600px]" />}><ChangesTab task={task} focus={focus} /></Suspense>
            </TabsContent>
            <TabsContent value="tests"><TestsTab task={task} /></TabsContent>
            <TabsContent value="review"><ReviewTab task={task} onOpenFile={(path, line) => { setFocus({ path, line }); setTab("changes"); }} /></TabsContent>
            <TabsContent value="agents"><AgentsTab task={task} /></TabsContent>
            <TabsContent value="logs"><LogsTab events={events} live={stream === "live"} /></TabsContent>
          </Tabs>
        </div>
      </Page>

      <Dialog open={confirmCancel} onOpenChange={setConfirmCancel}>
        <DialogContent title="Cancel this task?" description="Agents stop after the current step. The checkpoint, branch and all artifacts are preserved."
          footer={<><Button onClick={() => setConfirmCancel(false)}>Keep running</Button><Button variant="danger" loading={cancel.isPending} onClick={() => cancel.mutate()}>Cancel task</Button></>}>
          {cancel.error ? <ErrorState error={cancel.error} /> : <p className="text-sm text-muted-foreground">Pending approvals for this task will expire.</p>}
        </DialogContent>
      </Dialog>
    </div>
  );
}
