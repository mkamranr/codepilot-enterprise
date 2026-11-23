import { useQuery } from "@tanstack/react-query";
import { ArrowRight, CheckCircle2, GitMerge, Hand, ListChecks, Rocket, XCircle } from "lucide-react";
import type { ReactNode } from "react";
import { Link } from "react-router-dom";
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { Page, PageHeader } from "@/components/layout/AppShell";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardBody, CardHeader } from "@/components/ui/card";
import { EmptyState, ErrorState, ProgressBar, Skeleton } from "@/components/ui/feedback";
import { CreateTaskDialog } from "@/features/tasks/CreateTaskDialog";
import { usePermissions } from "@/hooks/useAuth";
import { get } from "@/lib/api";
import { AGENT_LABEL, APPROVAL_LABEL } from "@/lib/status";
import type { DashboardSummary } from "@/lib/types";
import { cn, timeAgo } from "@/lib/utils";
import { StatusBadge } from "../tasks/components";

function Stat({ icon, label, value, tint, hint }: { icon: ReactNode; label: string; value: ReactNode; tint: string; hint?: string }) {
  return (
    <Card className="flex items-center gap-4 px-5 py-4">
      <div className={cn("flex size-11 shrink-0 items-center justify-center rounded-full [&_svg]:size-5", tint)}>{icon}</div>
      <div>
        <div className="text-2xl font-bold tracking-tight">{value}</div>
        <div className="text-xs text-muted-foreground">{label}</div>
        {hint && <div className="mt-0.5 text-[11px] text-muted-foreground">{hint}</div>}
      </div>
    </Card>
  );
}

export function DashboardPage() {
  const { me, has } = usePermissions();
  const { data, isLoading, error, refetch } = useQuery({ queryKey: ["dashboard"], queryFn: () => get<DashboardSummary>("/dashboard/summary"), refetchInterval: 15_000 });
  const firstName = (me?.full_name ?? me?.username ?? "").split(" ")[0];

  return (
    <Page>
      <PageHeader title={`Welcome back${firstName ? `, ${firstName}` : ""}!`} description="Your autonomous engineering team at a glance."
        actions={has("tasks.create") ? <CreateTaskDialog trigger={<Button variant="primary"><Rocket /> New task</Button>} /> : null} />
      {error && <ErrorState error={error} retry={refetch} />}
      {isLoading || !data ? (
        <div className="grid gap-4 md:grid-cols-4">{[0, 1, 2, 3].map((i) => <Skeleton key={i} className="h-24" />)}</div>
      ) : (
        <div className="space-y-5">
          <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-5">
            <Stat icon={<ListChecks />} label="Total tasks" value={data.metrics.total_tasks} tint="bg-primary-soft text-primary" />
            <Stat icon={<Rocket />} label="Running now" value={data.metrics.active_tasks} tint="bg-info-soft text-info" />
            <Stat icon={<Hand />} label="Awaiting approval" value={data.metrics.awaiting_approval} tint="bg-warning-soft text-warning" />
            <Stat icon={<CheckCircle2 />} label="Completed" value={data.metrics.completed} tint="bg-success-soft text-success"
              hint={data.metrics.success_rate != null ? `${data.metrics.success_rate}% success rate` : undefined} />
            <Stat icon={<GitMerge />} label="Merge requests" value={data.metrics.merge_requests} tint="bg-primary-soft text-primary" />
          </div>

          <div className="grid gap-5 xl:grid-cols-[1fr_380px]">
            <Card>
              <CardHeader title="Active executions" description="Live engineering tasks" action={<Link to="/tasks" className="text-xs font-medium text-primary">View all →</Link>} />
              <CardBody className="pt-0">
                {data.active_executions.length === 0 ? <EmptyState icon={<Rocket />} title="Nothing running" description="Start a task from an issue or describe a change." /> : (
                  <div className="divide-y">
                    {data.active_executions.map((t) => (
                      <Link key={t.id} to={`/tasks/${t.id}`} className="flex items-center gap-4 py-3 hover:bg-muted/40">
                        <div className="min-w-0 flex-1">
                          <div className="truncate font-medium">{t.title}</div>
                          <div className="truncate text-xs text-muted-foreground">{t.project.path_with_namespace}{t.issue_iid ? ` · #${t.issue_iid}` : ""}{t.current_agent ? ` · ${AGENT_LABEL[t.current_agent] ?? t.current_agent}` : ""}</div>
                        </div>
                        <div className="hidden w-40 items-center gap-2 sm:flex"><ProgressBar value={t.progress} /><span className="w-8 text-right font-mono text-xs text-muted-foreground">{t.progress}%</span></div>
                        <StatusBadge status={t.status} />
                      </Link>
                    ))}
                  </div>
                )}
              </CardBody>
            </Card>

            <Card>
              <CardHeader title="Pending approvals" action={<Link to="/approvals" className="text-xs font-medium text-primary">Approval center →</Link>} />
              <CardBody className="pt-0">
                {data.pending_approvals.length === 0 ? <EmptyState icon={<CheckCircle2 />} title="No pending approvals" /> : (
                  <div className="space-y-2">
                    {data.pending_approvals.map((a) => (
                      <Link key={a.id} to={`/tasks/${a.task_id}`} className="block rounded-md border px-3 py-2.5 hover:border-primary/40 hover:bg-primary-soft/40">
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

          <div className="grid gap-5 xl:grid-cols-[1fr_380px]">
            <Card>
              <CardHeader title="Tasks by project" description="Completed, active and failed tasks" />
              <CardBody className="h-64">
                {data.project_activity.length === 0 ? <EmptyState title="No task history yet" /> : (
                  <ResponsiveContainer width="100%" height="100%">
                    <BarChart data={data.project_activity.map((p) => ({ ...p, name: p.project.split("/").pop() }))} barSize={18}>
                      <CartesianGrid vertical={false} stroke="hsl(220 14% 92%)" />
                      <XAxis dataKey="name" tickLine={false} axisLine={false} fontSize={11} />
                      <YAxis allowDecimals={false} tickLine={false} axisLine={false} fontSize={11} width={28} />
                      <Tooltip cursor={{ fill: "hsl(245 90% 97%)" }} contentStyle={{ borderRadius: 8, fontSize: 12 }} />
                      <Bar dataKey="completed" stackId="a" fill="hsl(152 62% 38%)" name="Completed" />
                      <Bar dataKey="active" stackId="a" fill="hsl(245 79% 61%)" name="Active" />
                      <Bar dataKey="failed" stackId="a" fill="hsl(0 72% 51%)" name="Failed" radius={[4, 4, 0, 0]} />
                    </BarChart>
                  </ResponsiveContainer>
                )}
              </CardBody>
            </Card>
            <Card>
              <CardHeader title="Recent activity" action={<Link to="/activity" className="text-xs font-medium text-primary">View all →</Link>} />
              <CardBody className="space-y-3 pt-0">
                {data.recent_activity.length === 0 && <p className="text-xs text-muted-foreground">No activity yet.</p>}
                {data.recent_activity.slice(0, 7).map((e) => (
                  <Link key={e.id} to={`/tasks/${e.task_id}`} className="flex gap-3 text-sm">
                    <span className={cn("mt-1.5 size-2 shrink-0 rounded-full", e.level === "error" ? "bg-danger" : e.event === "merge_request.created" ? "bg-success" : "bg-primary")} />
                    <span className="min-w-0 flex-1">
                      <span className="line-clamp-1 font-medium">{e.message}</span>
                      <span className="line-clamp-1 text-xs text-muted-foreground">{e.task_title}</span>
                    </span>
                    <span className="shrink-0 text-[11px] text-muted-foreground">{timeAgo(e.timestamp)}</span>
                  </Link>
                ))}
              </CardBody>
            </Card>
          </div>

          <Card>
            <CardHeader title="Recent tasks" action={<Button asChild size="sm" variant="ghost"><Link to="/tasks">All tasks <ArrowRight /></Link></Button>} />
            <CardBody className="pt-0">
              {data.recent_tasks.length === 0 ? <EmptyState icon={<XCircle />} title="No tasks yet" /> : (
                <div className="divide-y">
                  {data.recent_tasks.map((t) => (
                    <Link key={t.id} to={`/tasks/${t.id}`} className="flex items-center gap-4 py-2.5 text-sm hover:bg-muted/40">
                      <span className="min-w-0 flex-1 truncate font-medium">{t.title}</span>
                      <span className="hidden truncate text-xs text-muted-foreground md:block">{t.project.path_with_namespace}</span>
                      <span className="w-20 text-right text-xs text-muted-foreground">{timeAgo(t.updated_at)}</span>
                      <StatusBadge status={t.status} />
                    </Link>
                  ))}
                </div>
              )}
            </CardBody>
          </Card>
        </div>
      )}
    </Page>
  );
}
