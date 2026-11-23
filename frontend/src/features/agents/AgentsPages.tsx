import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowRight, Bot, CheckCircle2, Clock3, FileText, Pause, Play, Settings2, Sparkles, TrendingUp } from "lucide-react";
import { Link, useParams } from "react-router-dom";
import { Page } from "@/components/layout/AppShell";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardBody, CardHeader } from "@/components/ui/card";
import { EmptyState, ErrorState, Skeleton } from "@/components/ui/feedback";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { AGENT_STATUS, Pill, Sparkline } from "@/components/ui/visuals";
import { usePermissions } from "@/hooks/useAuth";
import { get, put } from "@/lib/api";
import type { AgentCurrentTask, AgentDetail, AgentStatus, AgentSummary } from "@/lib/types";
import { cn, formatDuration, formatNumber, humanize, timeAgo } from "@/lib/utils";

function StatusPill({ status }: { status: AgentStatus }) {
  const s = AGENT_STATUS[status];
  return <Pill className={s.className}><span className={cn("size-1.5 rounded-full", s.dot)} />{s.label}</Pill>;
}

function AgentAvatar({ size = "md" }: { size?: "md" | "lg" }) {
  return (
    <div className={cn("flex shrink-0 items-center justify-center rounded-xl bg-primary-soft text-primary",
      size === "lg" ? "size-14 [&_svg]:size-8" : "size-11 [&_svg]:size-6")}>
      <Bot />
    </div>
  );
}

function CurrentTaskCard({ task, compact = false }: { task: AgentCurrentTask; compact?: boolean }) {
  const elapsed = Date.now() - new Date(task.started_at).getTime();
  return (
    <div className={cn("rounded-xl border border-primary/15 bg-gradient-to-br from-primary-soft to-white", compact ? "p-3" : "p-5")}>
      {!compact && <div className="mb-3 text-[15px] font-semibold">Working on…</div>}
      <div className={cn("font-semibold", compact ? "line-clamp-1 text-sm" : "text-base")}>{task.title}</div>
      <div className="mt-1 text-xs text-muted-foreground">{task.project} · {humanize(task.stage)}{task.iteration > 1 ? ` · iteration ${task.iteration}` : ""}</div>
      <div className="mt-4 flex items-center gap-3">
        <div className="h-2 flex-1 overflow-hidden rounded-full bg-white/80 ring-1 ring-primary/10">
          <div className="h-full rounded-full bg-primary" style={{ width: `${task.progress}%` }} />
        </div>
        <span className="text-xs font-semibold tabular-nums">{task.progress}%</span>
      </div>
      <div className="mt-3 flex items-center justify-between gap-2">
        <span className="text-xs text-muted-foreground">Started {timeAgo(task.started_at)} · running {formatDuration(elapsed)}</span>
        {!compact && <Button asChild size="sm"><Link to={`/tasks/${task.task_id}`}>View details <ArrowRight /></Link></Button>}
      </div>
    </div>
  );
}

function AgentCard({ agent }: { agent: AgentSummary }) {
  const st = agent.stats;
  return (
    <Card className="flex flex-col transition-shadow hover:shadow-md">
      <Link to={`/agents/${agent.name}`} className="flex flex-1 flex-col p-5">
        <div className="flex items-start gap-3">
          <AgentAvatar />
          <div className="min-w-0 flex-1">
            <div className="flex items-center gap-2"><span className="truncate font-semibold">{agent.display_name}</span><StatusPill status={agent.status} /></div>
            <div className="mt-0.5 truncate text-xs text-muted-foreground">{agent.uses_llm ? agent.model ?? "No model assigned" : "Deterministic (no LLM)"}</div>
          </div>
        </div>
        {agent.description && <p className="mt-3 line-clamp-2 text-xs text-muted-foreground">{agent.description}</p>}
        <div className="mt-4 grid grid-cols-3 gap-2 text-center">
          {[["Tasks", formatNumber(st.tasks_completed)], ["Success", st.success_rate != null ? `${Math.round(st.success_rate)}%` : "—"], ["Avg. time", formatDuration(st.avg_duration_ms)]].map(([k, v]) => (
            <div key={k} className="rounded-lg bg-muted/60 px-2 py-2"><div className="text-sm font-semibold">{v}</div><div className="text-[11px] text-muted-foreground">{k}</div></div>
          ))}
        </div>
        <div className="mt-4 flex-1">
          {agent.current_tasks[0] ? <CurrentTaskCard task={agent.current_tasks[0]} compact /> : <Sparkline values={st.daily} height={40} />}
        </div>
      </Link>
    </Card>
  );
}

export function AgentsPage() {
  const { data, isLoading, error, refetch } = useQuery({ queryKey: ["agents"], queryFn: () => get<AgentSummary[]>("/agents"), refetchInterval: 10_000 });
  const counts = (data ?? []).reduce((c, a) => ({ ...c, [a.status]: (c[a.status] ?? 0) + 1 }), {} as Partial<Record<AgentStatus, number>>);
  return (
    <Page>
      <div className="mb-6 flex flex-wrap items-start justify-between gap-4">
        <div>
          <h1 className="text-[26px] font-bold leading-tight tracking-tight">Agents</h1>
          <p className="mt-1.5 text-sm text-muted-foreground">Your AI engineering team — live status and performance over the last 30 days.</p>
        </div>
        <div className="flex gap-4">
          {(["busy", "healthy", "offline"] as const).map((s) => (
            <span key={s} className="flex items-center gap-1.5 text-sm text-slate-600">
              <span className={cn("size-2.5 rounded-full", AGENT_STATUS[s].dot)} />{AGENT_STATUS[s].label}<b className="text-foreground">{counts[s] ?? 0}</b>
            </span>
          ))}
        </div>
      </div>
      {error && <ErrorState error={error} retry={refetch} />}
      {isLoading ? <div className="grid gap-5 md:grid-cols-2 xl:grid-cols-3">{[0, 1, 2, 3, 4, 5].map((i) => <Skeleton key={i} className="h-64" />)}</div>
        : !data?.length ? <EmptyState icon={<Bot />} title="No agents configured" /> : (
          <div className="grid gap-5 md:grid-cols-2 xl:grid-cols-3">{data.map((a) => <AgentCard key={a.name} agent={a} />)}</div>
        )}
    </Page>
  );
}

export function AgentDetailPage() {
  const { name = "" } = useParams();
  const { has } = usePermissions();
  const qc = useQueryClient();
  const { data: agent, isLoading, error, refetch } = useQuery({ queryKey: ["agents", name], queryFn: () => get<AgentDetail>(`/agents/${name}`), refetchInterval: 10_000 });
  const toggle = useMutation({
    mutationFn: (a: AgentDetail) => put(`/admin/agents/${a.id}`, {
      display_name: a.display_name, description: a.description, enabled: !a.enabled, model_profile_id: a.configuration.model_profile_id,
      max_iterations: a.configuration.max_iterations, max_tokens: a.configuration.max_tokens, timeout_seconds: a.configuration.timeout_seconds,
      retry_limit: a.configuration.retry_limit, allowed_tools: a.configuration.allowed_tools, required_approval: a.configuration.required_approval,
      configuration: a.configuration.settings,
    }),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ["agents"] }),
  });
  if (isLoading) return <Page><Skeleton className="h-96" /></Page>;
  if (error || !agent) return <Page><ErrorState error={error} retry={refetch} /></Page>;
  const st = agent.stats;
  const canManage = has("settings.manage");
  return (
    <Page>
      <div className="mb-3 flex items-center gap-1.5 text-xs text-muted-foreground"><Link to="/agents" className="hover:text-foreground">Agents</Link><span>›</span><span className="text-foreground">Agent Details</span></div>
      <div className="mb-6 flex flex-wrap items-start justify-between gap-4">
        <div className="flex items-center gap-4">
          <AgentAvatar size="lg" />
          <div>
            <div className="flex items-center gap-3"><h1 className="text-[24px] font-bold tracking-tight">{agent.display_name}</h1><StatusPill status={agent.status} /></div>
            <p className="mt-1 text-sm text-muted-foreground">{agent.description ?? humanize(agent.name)}</p>
          </div>
        </div>
        <div className="flex gap-2">
          {canManage && <Button onClick={() => toggle.mutate(agent)} loading={toggle.isPending}>{agent.enabled ? <><Pause /> Pause</> : <><Play /> Resume</>}</Button>}
          {has("settings.view") && <Button asChild><Link to="/admin/configuration?tab=agents"><Settings2 /> Configure</Link></Button>}
          <Button asChild><Link to={`/activity?agent=${agent.name}`}><FileText /> View Logs</Link></Button>
        </div>
      </div>
      {toggle.error && <div className="mb-4"><ErrorState error={toggle.error} /></div>}
      <Tabs defaultValue="current">
        <TabsList>
          <TabsTrigger value="current"><Sparkles />Current Task</TabsTrigger>
          <TabsTrigger value="performance">Performance</TabsTrigger>
          <TabsTrigger value="activity">Activity</TabsTrigger>
          <TabsTrigger value="settings">Settings</TabsTrigger>
        </TabsList>
        <TabsContent value="current">
          <div className="grid gap-6 xl:grid-cols-[1fr_380px]">
            <div className="space-y-4">
              {agent.current_tasks.length ? agent.current_tasks.map((t) => <CurrentTaskCard key={t.task_id} task={t} />) : (
                <Card><EmptyState icon={<Clock3 />} title={agent.enabled ? "Idle" : "Paused"} description={agent.enabled ? "This agent will pick up the next workflow step that needs it." : "Paused agents are skipped; tasks needing them wait for intervention."} /></Card>
              )}
            </div>
            <Card>
              <CardHeader title="Agent Stats" />
              <CardBody className="space-y-4 pt-1">
                {[[<CheckCircle2 key="a" className="size-4 text-success" />, "Tasks Completed", formatNumber(st.tasks_completed)],
                  [<CheckCircle2 key="b" className="size-4 text-success" />, "Success Rate", st.success_rate != null ? `${st.success_rate}%` : "—"],
                  [<Clock3 key="c" className="size-4 text-slate-500" />, "Avg. Completion Time", formatDuration(st.avg_duration_ms)]].map(([icon, k, v]) => (
                  <div key={String(k)} className="flex items-center gap-3 text-sm">{icon}<span className="flex-1 text-slate-600">{k}</span><span className="font-semibold">{v}</span></div>
                ))}
                <Sparkline values={st.daily} height={56} className="mt-2" />
                <div className="text-right text-[11px] text-muted-foreground">Completed runs per day, last 14 days</div>
              </CardBody>
            </Card>
          </div>
        </TabsContent>
        <TabsContent value="performance">
          <div className="grid gap-5 sm:grid-cols-2 xl:grid-cols-4">
            {[["Runs (30 days)", formatNumber(st.executions)], ["Failed runs", formatNumber(st.failed)], ["Tokens used", formatNumber(st.tokens)], ["Last active", timeAgo(st.last_active_at)]].map(([k, v]) => (
              <Card key={k} className="p-5"><div className="text-2xl font-bold">{v}</div><div className="text-xs text-muted-foreground">{k}</div></Card>
            ))}
          </div>
          <Card className="mt-5"><CardHeader title="Daily completed runs" description="Last 14 days" action={<TrendingUp className="size-4 text-primary" />} /><CardBody><Sparkline values={st.daily} height={120} /></CardBody></Card>
        </TabsContent>
        <TabsContent value="activity">
          <Card className="overflow-x-auto">
            {agent.recent_executions.length === 0 ? <EmptyState title="No runs yet" /> : (
              <table className="w-full text-sm">
                <thead className="border-b text-left text-xs text-muted-foreground"><tr>{["Task", "Stage", "Status", "Model", "Tokens", "Duration", "Started"].map((h) => <th key={h} className="px-4 py-2.5 font-medium">{h}</th>)}</tr></thead>
                <tbody className="divide-y">{agent.recent_executions.map((e) => (
                  <tr key={e.id} className="hover:bg-muted/40">
                    <td className="px-4 py-2.5"><Link to={`/tasks/${e.task_id}`} className="font-medium hover:text-primary">{e.task_title}</Link><div className="text-xs text-muted-foreground">{e.project}</div></td>
                    <td className="px-4 py-2.5 text-xs">{humanize(e.stage)}{e.iteration > 1 ? ` · #${e.iteration}` : ""}</td>
                    <td className="px-4 py-2.5"><Badge tone={e.status === "completed" ? "success" : e.status === "failed" ? "danger" : "info"}>{e.status}</Badge></td>
                    <td className="px-4 py-2.5 font-mono text-xs">{e.model ?? "—"}</td>
                    <td className="px-4 py-2.5 text-xs tabular-nums">{formatNumber(e.tokens)}</td>
                    <td className="px-4 py-2.5 text-xs tabular-nums">{formatDuration(e.duration_ms)}</td>
                    <td className="px-4 py-2.5 text-xs text-muted-foreground">{timeAgo(e.started_at)}</td>
                  </tr>
                ))}</tbody>
              </table>
            )}
          </Card>
        </TabsContent>
        <TabsContent value="settings">
          <Card>
            <CardBody className="grid gap-x-8 gap-y-4 pt-5 sm:grid-cols-2 lg:grid-cols-3">
              {[["Model profile", agent.model_profile ?? "—"], ["Model", agent.model ?? "—"], ["Active prompt", agent.configuration.active_prompt_version ? `v${agent.configuration.active_prompt_version}` : "—"],
                ["Max iterations", agent.configuration.max_iterations], ["Timeout", `${agent.configuration.timeout_seconds}s`], ["Retry limit", agent.configuration.retry_limit],
                ["Max tokens", agent.configuration.max_tokens ?? "Model default"], ["Requires approval", agent.configuration.required_approval ? "Yes" : "No"],
                ["Allowed tools", agent.configuration.allowed_tools.join(", ") || "None"]].map(([k, v]) => (
                <div key={String(k)}><div className="text-xs text-muted-foreground">{k}</div><div className="mt-0.5 text-sm font-medium">{v}</div></div>
              ))}
            </CardBody>
            {has("settings.view") && <div className="border-t px-5 py-3 text-xs text-muted-foreground">Change these in <Link to="/admin/configuration?tab=agents" className="font-medium text-primary">Admin Configuration → Agent Settings</Link>; they apply to the next agent step.</div>}
          </Card>
        </TabsContent>
      </Tabs>
    </Page>
  );
}
