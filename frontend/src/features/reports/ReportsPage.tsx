import { useQuery } from "@tanstack/react-query";
import { CheckCircle2, Clock3, GitMerge, Rocket } from "lucide-react";
import { useState } from "react";
import { Bar, BarChart, CartesianGrid, Legend, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { Page, PageHeader } from "@/components/layout/AppShell";
import { Card, CardBody, CardHeader } from "@/components/ui/card";
import { EmptyState, ErrorState, Skeleton } from "@/components/ui/feedback";
import { Select } from "@/components/ui/form";
import { ProgressLine, StatTile } from "@/components/ui/visuals";
import { get } from "@/lib/api";
import type { AgentSummary, DashboardPeriod, DashboardSummary } from "@/lib/types";
import { formatDuration, formatNumber } from "@/lib/utils";

const DAYS: Record<DashboardPeriod, number> = { "7d": 7, "30d": 30, "90d": 90 };

export function ReportsPage() {
  const [period, setPeriod] = useState<DashboardPeriod>("30d");
  const summary = useQuery({ queryKey: ["dashboard", period], queryFn: () => get<DashboardSummary>("/dashboard/summary", { period }) });
  const agents = useQuery({ queryKey: ["agents", "report", period], queryFn: () => get<AgentSummary[]>("/agents", { days: DAYS[period] }) });
  const pm = summary.data?.period_metrics;
  const fmtDay = (iso: string) => new Date(`${iso}T00:00:00`).toLocaleDateString(undefined, { month: "short", day: "numeric" });

  return (
    <Page>
      <PageHeader title="Reports" description="Delivery throughput, cycle time and agent usage across the projects you can access."
        actions={<Select aria-label="Period" value={period} onChange={(e) => setPeriod(e.target.value as DashboardPeriod)} className="h-9 w-40">
          <option value="7d">Last 7 days</option><option value="30d">Last 30 days</option><option value="90d">Last 90 days</option>
        </Select>} />
      {summary.error && <ErrorState error={summary.error} retry={summary.refetch} />}
      {!summary.data || !pm ? <div className="grid gap-5 md:grid-cols-4">{[0, 1, 2, 3].map((i) => <Skeleton key={i} className="h-32" />)}</div> : (
        <div className="space-y-6">
          <div className="grid gap-5 sm:grid-cols-2 xl:grid-cols-4">
            <StatTile icon={<Rocket />} tint="bg-primary-soft text-primary" value={pm.tasks_created} label="Tasks created" trend={pm.trends.tasks_created} />
            <StatTile icon={<CheckCircle2 />} tint="bg-success-soft text-success" value={pm.tasks_completed} label="Tasks completed" trend={pm.trends.tasks_completed} />
            <StatTile icon={<Clock3 />} tint="bg-warning-soft text-warning" value={pm.avg_completion_seconds ? formatDuration(pm.avg_completion_seconds * 1000) : "—"} label="Avg. cycle time" trend={pm.trends.avg_completion_seconds} trendInverse />
            <StatTile icon={<GitMerge />} tint="bg-info-soft text-info" value={pm.merge_requests} label="Merge requests opened" trend={pm.trends.merge_requests} />
          </div>
          <Card>
            <CardHeader title="Completed tasks per day" description="Compared with the previous period of the same length" />
            <CardBody className="h-72 pt-0">
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={summary.data.series} barGap={2} margin={{ left: -18, right: 8 }}>
                  <CartesianGrid vertical={false} stroke="hsl(220 14% 93%)" />
                  <XAxis dataKey="date" tickFormatter={fmtDay} tickLine={false} axisLine={false} fontSize={11} minTickGap={20} />
                  <YAxis allowDecimals={false} tickLine={false} axisLine={false} fontSize={11} />
                  <Tooltip labelFormatter={(l) => fmtDay(String(l))} contentStyle={{ borderRadius: 8, fontSize: 12 }} />
                  <Legend iconType="circle" wrapperStyle={{ fontSize: 12 }} />
                  <Bar dataKey="completed" name="This period" fill="hsl(245 79% 61%)" radius={[4, 4, 0, 0]} />
                  <Bar dataKey="previous" name="Previous period" fill="hsl(220 13% 82%)" radius={[4, 4, 0, 0]} />
                </BarChart>
              </ResponsiveContainer>
            </CardBody>
          </Card>
          <div className="grid gap-6 xl:grid-cols-2">
            <Card>
              <CardHeader title="Projects" description="All-time tasks by outcome" />
              {summary.data.project_activity.length === 0 ? <EmptyState title="No tasks yet" /> : (
                <table className="w-full text-sm">
                  <thead className="border-y text-left text-xs text-muted-foreground"><tr>{["Project", "Tasks", "Completed", "Failed", "Completion"].map((h) => <th key={h} className="px-5 py-2.5 font-medium">{h}</th>)}</tr></thead>
                  <tbody className="divide-y">{summary.data.project_activity.map((p) => (
                    <tr key={p.project}><td className="px-5 py-3 font-medium">{p.project}</td><td className="px-5 py-3">{p.total}</td><td className="px-5 py-3">{p.completed}</td>
                      <td className="px-5 py-3">{p.failed ?? 0}</td><td className="w-48 px-5 py-3"><ProgressLine value={p.total ? Math.round((p.completed / p.total) * 100) : 0} /></td></tr>
                  ))}</tbody>
                </table>
              )}
            </Card>
            <Card>
              <CardHeader title="Agent usage" description={`Last ${DAYS[period]} days`} />
              {agents.isLoading ? <Skeleton className="m-5 h-40" /> : (
                <table className="w-full text-sm">
                  <thead className="border-y text-left text-xs text-muted-foreground"><tr>{["Agent", "Runs", "Success", "Avg. time", "Tokens"].map((h) => <th key={h} className="px-5 py-2.5 font-medium">{h}</th>)}</tr></thead>
                  <tbody className="divide-y">{(agents.data ?? []).map((a) => (
                    <tr key={a.name}><td className="px-5 py-3 font-medium">{a.display_name}</td><td className="px-5 py-3">{formatNumber(a.stats.executions)}</td>
                      <td className="px-5 py-3">{a.stats.success_rate != null ? `${a.stats.success_rate}%` : "—"}</td>
                      <td className="px-5 py-3">{formatDuration(a.stats.avg_duration_ms)}</td><td className="px-5 py-3">{formatNumber(a.stats.tokens)}</td></tr>
                  ))}</tbody>
                </table>
              )}
            </Card>
          </div>
        </div>
      )}
    </Page>
  );
}
