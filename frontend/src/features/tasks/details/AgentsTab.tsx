import { useQuery } from "@tanstack/react-query";
import { Bot } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Card } from "@/components/ui/card";
import { EmptyState, ErrorState, Skeleton, Spinner } from "@/components/ui/feedback";
import { taskKeys } from "@/hooks/useTaskEventStream";
import { get } from "@/lib/api";
import { AGENT_LABEL } from "@/lib/status";
import type { AgentExecution, Task } from "@/lib/types";
import { formatDuration, formatNumber, humanize } from "@/lib/utils";

export function AgentsTab({ task }: { task: Task }) {
  const { data, isLoading, error, refetch } = useQuery({ queryKey: taskKeys.agents(task.id), queryFn: () => get<AgentExecution[]>(`/tasks/${task.id}/agents`) });
  if (isLoading) return <Skeleton className="h-60" />;
  if (error) return <ErrorState error={error} retry={refetch} />;
  if (!data?.length) return <Card><EmptyState icon={<Bot />} title="No agent executions yet" /></Card>;
  return (
    <Card className="overflow-x-auto">
      <table className="w-full text-sm">
        <thead className="border-b bg-muted/50 text-left text-xs text-muted-foreground">
          <tr>{["Agent", "Stage", "Model", "Prompt", "Status", "Tokens in / out", "Duration", "Retries", "Started"].map((h) => <th key={h} className="px-4 py-2.5 font-medium">{h}</th>)}</tr>
        </thead>
        <tbody className="divide-y">
          {data.map((a) => (
            <tr key={a.id} className="hover:bg-muted/40">
              <td className="px-4 py-2.5 font-medium">{AGENT_LABEL[a.agent] ?? a.agent}</td>
              <td className="px-4 py-2.5 text-muted-foreground">{humanize(a.stage)}{a.iteration > 1 ? ` · #${a.iteration}` : ""}</td>
              <td className="px-4 py-2.5 font-mono text-xs">{a.model ?? "—"}</td>
              <td className="px-4 py-2.5 text-xs">{a.prompt_version ? `v${a.prompt_version}` : "—"}</td>
              <td className="px-4 py-2.5">
                {a.status === "running" ? <span className="inline-flex items-center gap-1.5 text-primary"><Spinner className="text-primary" />Running</span>
                  : <Badge tone={a.status === "completed" ? "success" : a.status === "failed" ? "danger" : "neutral"} title={a.error ?? undefined}>{humanize(a.status)}</Badge>}
              </td>
              <td className="px-4 py-2.5 font-mono text-xs">{formatNumber(a.tokens_input)} / {formatNumber(a.tokens_output)}</td>
              <td className="px-4 py-2.5 font-mono text-xs">{formatDuration(a.duration_ms)}</td>
              <td className="px-4 py-2.5 text-xs">{a.retry_count}</td>
              <td className="px-4 py-2.5 text-xs text-muted-foreground">{new Date(a.started_at).toLocaleTimeString()}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </Card>
  );
}
