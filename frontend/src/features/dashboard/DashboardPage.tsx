import { useQuery } from "@tanstack/react-query";
import { CheckCircle2, Clock3, Code2, Rocket } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router-dom";
import { Area, CartesianGrid, ComposedChart, Line, ReferenceDot, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { Page } from "@/components/layout/AppShell";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardBody, CardHeader } from "@/components/ui/card";
import { EmptyState, ErrorState, Skeleton } from "@/components/ui/feedback";
import { Select } from "@/components/ui/form";
import { AGENT_STATUS, ProgressLine, Ring, StatTile } from "@/components/ui/visuals";
import { CreateTaskDialog } from "@/features/tasks/CreateTaskDialog";
import { usePermissions } from "@/hooks/useAuth";
import { get } from "@/lib/api";
import { AGENT_LABEL, APPROVAL_LABEL } from "@/lib/status";
import type { AgentStatus, DashboardPeriod, DashboardSummary } from "@/lib/types";
import { cn, formatDuration, timeAgo } from "@/lib/utils";
import { StatusBadge } from "../tasks/components";

const PERIOD_LABEL: Record<DashboardPeriod, string> = { "7d": "Last 7 days", "30d": "Last 30 days", "90d": "Last 90 days" };

function ImpactChart({ data, period }: { data: DashboardSummary["series"]; period: DashboardPeriod }) {
  const fmt = (iso: string) => new Date(`${iso}T00:00:00`).toLocaleDateString(undefined, period === "7d" ? { weekday: "short" } : { month: "short", day: "numeric" });
  const peak = data.reduce((m, d) => Math.max(m, d.completed), 0);
  const peakPoint = [...data].reverse().find((d) => d.completed === peak && peak > 0);
  return (
    <ResponsiveContainer width="100%" height="100%">
      <ComposedChart data={data} margin={{ top: 16, right: 12, left: -18, bottom: 0 }}>
        <defs>
          <linearGradient id="impact" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stopColor="hsl(245 79% 61%)" stopOpacity={0.22} />
            <stop offset="100%" stopColor="hsl(245 79% 61%)" stopOpacity={0.02} />
          </linearGradient>
        </defs>
        <CartesianGrid vertical={false} stroke="hsl(220 14% 93%)" />
        <XAxis dataKey="date" tickFormatter={fmt} tickLine={false} axisLine={false} fontSize={11} interval="preserveStartEnd" minTickGap={16} />
        <YAxis allowDecimals={false} tickLine={false} axisLine={false} fontSize={11} domain={[0, Math.max(4, Math.ceil(peak * 1.25))]} />
        <Tooltip labelFormatter={(l) => fmt(String(l))} contentStyle={{ borderRadius: 8, fontSize: 12, borderColor: "hsl(220 14% 90%)" }} />
        <Line type="monotone" dataKey="previous" name="Previous period" stroke="hsl(220 10% 70%)" strokeDasharray="4 4" strokeWidth={1.5} dot={false} isAnimationActive={false} />
        <Area type="monotone" dataKey="completed" name="Tasks completed" stroke="hsl(245 79% 61%)" strokeWidth={2.5} fill="url(#impact)"
          dot={{ r: 3.5, fill: "hsl(245 79% 61%)", strokeWidth: 0 }} activeDot={{ r: 5 }} isAnimationActive={false} />
        {peakPoint && (
          <ReferenceDot x={peakPoint.date} y={peakPoint.completed} r={0} label={({ viewBox }: { viewBox?: { x?: number; y?: number } }) => (
            <g transform={`translate(${(viewBox?.x ?? 0) - 14}, ${(viewBox?.y ?? 0) - 30})`}>
              <rect width="28" height="20" rx="10" fill="hsl(245 79% 61%)" />
              <text x="14" y="14" textAnchor="middle" fontSize="11" fontWeight="600" fill="white">{peakPoint.completed}</text>
            </g>
          )} />
        )}
      </ComposedChart>
    </ResponsiveContainer>
  );
}

function AgentStatusCard({ counts }: { counts: Record<AgentStatus, number> }) {
  const total = counts.healthy + counts.busy + counts.offline;
  const online = counts.healthy + counts.busy;
  const pct = total ? Math.round((online / total) * 100) : 0;
  return (
    <Card>
      <CardHeader title="Agent Status" action={<Link to="/agents" className="text-xs font-medium text-primary">View all →</Link>} />
      <CardBody className="flex items-center gap-8 pt-2">
        <Ring size={156} stroke={16} segments={(["healthy", "busy", "offline"] as const).map((k) => ({ value: counts[k], color: AGENT_STATUS[k].color }))}>
          <div className="text-[28px] font-bold leading-none">{pct}%</div>
          <div className="mt-1 text-xs text-muted-foreground">Available</div>
        </Ring>
        <div className="flex-1 space-y-4">
          {(["healthy", "busy", "offline"] as const).map((k) => (
            <div key={k} className="flex items-center gap-2 text-sm">
              <span className={cn("size-2.5 rounded-full", AGENT_STATUS[k].dot)} />
              <span className="flex-1 text-slate-600">{AGENT_STATUS[k].label}</span>
              <span className="font-semibold tabular-nums">{counts[k]}</span>
            </div>
          ))}
        </div>
      </CardBody>
    </Card>
  );
}

export function DashboardPage() {
  const { me, has } = usePermissions();
  const [period, setPeriod] = useState<DashboardPeriod>("7d");
  const { data, isLoading, error, refetch } = useQuery({
    queryKey: ["dashboard", period], queryFn: () => get<DashboardSummary>("/dashboard/summary", { period }), refetchInterval: 15_000,
  });
  const firstName = (me?.full_name ?? me?.username ?? "").split(" ")[0];
  const pm = data?.period_metrics;
  const agentsOnline = data ? data.agent_status.healthy + data.agent_status.busy : 0;

  return (
    <Page>
      <div className="mb-7 flex flex-wrap items-start justify-between gap-4">
        <div>
          <h1 className="text-[28px] font-bold leading-tight tracking-tight">Welcome back{firstName ? `, ${firstName}` : ""}!</h1>
          <p className="mt-1.5 text-[15px] text-muted-foreground">Your autonomous engineering team is hard at work.</p>
        </div>
        <div className="flex items-center gap-2">
          <Select aria-label="Period" value={period} onChange={(e) => setPeriod(e.target.value as DashboardPeriod)} className="h-9 w-36">
            {(Object.keys(PERIOD_LABEL) as DashboardPeriod[]).map((p) => <option key={p} value={p}>{PERIOD_LABEL[p]}</option>)}
          </Select>
          {has("tasks.create") && <CreateTaskDialog trigger={<Button variant="primary"><Rocket /> New task</Button>} />}
        </div>
      </div>
      {error && <ErrorState error={error} retry={refetch} />}
      {isLoading || !data || !pm ? (
        <div className="grid gap-5 md:grid-cols-4">{[0, 1, 2, 3].map((i) => <Skeleton key={i} className="h-32" />)}</div>
      ) : (
        <div className="space-y-6">
          <div className="grid gap-5 sm:grid-cols-2 xl:grid-cols-4">
            <StatTile icon={<Rocket />} tint="bg-primary-soft text-primary" value={pm.tasks_created} label="Total Tasks" trend={pm.trends.tasks_created} />
            <StatTile icon={<CheckCircle2 />} tint="bg-success-soft text-success" value={pm.tasks_completed} label="Completed" trend={pm.trends.tasks_completed} />
            <StatTile icon={<Clock3 />} tint="bg-warning-soft text-warning" value={pm.avg_completion_seconds ? formatDuration(pm.avg_completion_seconds * 1000).replace(/ \d+s$/, "") : "—"}
              label="Avg. Completion" trend={pm.trends.avg_completion_seconds} trendInverse />
            <StatTile icon={<Code2 />} tint="bg-info-soft text-info" value={agentsOnline} label="Active Agents"
              hint={data.agent_status.busy ? `${data.agent_status.busy} working now` : "All idle"} />
          </div>

          <div className="grid gap-6 xl:grid-cols-[1fr_400px]">
            <Card>
              <CardHeader title="Engineering Impact" action={
                <div className="flex items-center gap-4 text-xs text-muted-foreground">
                  <span className="flex items-center gap-1.5"><span className="size-2 rounded-full bg-primary" />Tasks Completed</span>
                  <span className="flex items-center gap-1.5"><span className="h-px w-3 border-t border-dashed border-slate-400" />Previous Period</span>
                </div>
              } />
              <CardBody className="h-64 pt-0"><ImpactChart data={data.series} period={period} /></CardBody>
            </Card>
            <AgentStatusCard counts={data.agent_status} />
          </div>

          <div className="grid gap-6 xl:grid-cols-[1fr_400px]">
            <Card>
              <CardHeader title="Active executions" description="Engineering tasks running right now" action={<Link to="/tasks" className="text-xs font-medium text-primary">View all →</Link>} />
              <CardBody className="pt-0">
                {data.active_executions.length === 0 ? <EmptyState icon={<Rocket />} title="Nothing running" description="Start a task from an issue or describe a change." /> : (
                  <div className="divide-y">
                    {data.active_executions.map((t) => (
                      <Link key={t.id} to={`/tasks/${t.id}`} className="flex items-center gap-4 py-3 hover:bg-muted/40">
                        <div className="min-w-0 flex-1">
                          <div className="truncate font-medium">{t.title}</div>
                          <div className="truncate text-xs text-muted-foreground">{t.project.path_with_namespace}{t.issue_iid ? ` · #${t.issue_iid}` : ""}{t.current_agent ? ` · ${AGENT_LABEL[t.current_agent] ?? t.current_agent}` : ""}</div>
                        </div>
                        <ProgressLine value={t.progress} className="hidden w-44 sm:flex" />
                        <StatusBadge status={t.status} />
                      </Link>
                    ))}
                  </div>
                )}
              </CardBody>
            </Card>
            <Card>
              <CardHeader title="Pending approvals" action={<Link to="/approvals" className="text-xs font-medium text-primary">View all →</Link>} />
              <CardBody className="pt-0">
                {data.pending_approvals.length === 0 ? <EmptyState icon={<CheckCircle2 />} title="No pending approvals" /> : (
                  <div className="space-y-2">
                    {data.pending_approvals.map((a) => (
                      <Link key={a.id} to={`/tasks/${a.task_id}`} className="block rounded-lg border px-3 py-2.5 hover:border-primary/40 hover:bg-primary-soft/40">
                        <div className="flex items-center justify-between gap-2">
                          <Badge tone="warning">{APPROVAL_LABEL[a.approval_type]}</Badge>
                          <span className="text-[11px] text-muted-foreground">{timeAgo(a.requested_at)}</span>
                        </div>
                        <div className="mt-1.5 truncate text-sm font-medium">{a.task?.title}</div>
                        <div className="truncate text-xs text-muted-foreground">{a.task?.project}</div>
                      </Link>
                    ))}
                  </div>
                )}
              </CardBody>
            </Card>
          </div>

          <div className="grid gap-6 xl:grid-cols-2">
            <Card>
              <CardHeader title="Recent Activity" action={<Link to="/activity" className="text-xs font-medium text-primary">View all →</Link>} />
              <CardBody className="space-y-4 pt-0">
                {data.recent_activity.length === 0 && <p className="text-xs text-muted-foreground">No activity yet.</p>}
                {data.recent_activity.slice(0, 6).map((e) => (
                  <Link key={e.id} to={`/tasks/${e.task_id}`} className="flex gap-3 text-sm">
                    <span className={cn("mt-0.5 flex size-6 shrink-0 items-center justify-center rounded-full",
                      e.level === "error" ? "bg-danger-soft text-danger" : e.event === "merge_request.created" ? "bg-success-soft text-success" : "bg-primary-soft text-primary")}>
                      <CheckCircle2 className="size-3.5" />
                    </span>
                    <span className="min-w-0 flex-1">
                      <span className="line-clamp-1 font-medium">{e.message}</span>
                      <span className="line-clamp-1 text-xs text-muted-foreground">{e.task_title}</span>
                    </span>
                    <span className="shrink-0 text-[11px] text-muted-foreground">{timeAgo(e.timestamp)}</span>
                  </Link>
                ))}
              </CardBody>
            </Card>
            <Card>
              <CardHeader title="Recent Tasks" action={<Link to="/tasks" className="text-xs font-medium text-primary">View all →</Link>} />
              <CardBody className="pt-0">
                {data.recent_tasks.length === 0 ? <EmptyState icon={<Rocket />} title="No tasks yet" /> : (
                  <div className="divide-y">
                    {data.recent_tasks.slice(0, 6).map((t) => (
                      <Link key={t.id} to={`/tasks/${t.id}`} className="flex items-center gap-4 py-2.5 text-sm hover:bg-muted/40">
                        <span className="min-w-0 flex-1"><span className="block truncate font-medium">{t.title}</span>
                          <span className="block truncate text-xs text-muted-foreground">{t.project.path_with_namespace}</span></span>
                        <span className="w-16 text-right text-xs text-muted-foreground">{timeAgo(t.updated_at)}</span>
                        <StatusBadge status={t.status} />
                      </Link>
                    ))}
                  </div>
                )}
              </CardBody>
            </Card>
          </div>
        </div>
      )}
    </Page>
  );
}
