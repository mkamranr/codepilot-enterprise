import { useQuery } from "@tanstack/react-query";
import { Bot, Cpu, GitBranch, Hash, RefreshCcw, Timer } from "lucide-react";
import type { ReactNode } from "react";
import { Card, CardBody, CardHeader } from "@/components/ui/card";
import { ProgressBar } from "@/components/ui/feedback";
import { taskKeys } from "@/hooks/useTaskEventStream";
import { get } from "@/lib/api";
import { AGENT_LABEL, isLive } from "@/lib/status";
import type { AgentExecution, Task } from "@/lib/types";
import { elapsed, formatDuration, formatNumber } from "@/lib/utils";
import { LiveDot } from "../components";

function Row({ icon, label, children }: { icon: ReactNode; label: string; children: ReactNode }) {
  return (
    <div className="flex items-start justify-between gap-3 py-1.5 text-sm">
      <span className="flex items-center gap-2 text-muted-foreground [&_svg]:size-4">{icon}{label}</span>
      <span className="min-w-0 text-right font-medium">{children}</span>
    </div>
  );
}

export function ExecutionPanel({ task, now }: { task: Task; now: number }) {
  const { data: agents } = useQuery({ queryKey: taskKeys.agents(task.id), queryFn: () => get<AgentExecution[]>(`/tasks/${task.id}/agents`) });
  const current = [...(agents ?? [])].reverse().find((a) => a.status === "running") ?? agents?.[agents.length - 1];
  const retries = (agents ?? []).reduce((n, a) => n + a.retry_count, 0);
  const tokens = task.tokens.input + task.tokens.output;
  const budget = task.tokens.budget;
  void now; // re-render tick for the elapsed timer
  const runMs = elapsed(task.execution_started_at, task.execution_completed_at);
  return (
    <Card>
      <CardHeader title="Execution" />
      <CardBody className="divide-y pt-0">
        <div className="pb-2">
          <Row icon={<Bot />} label="Agent">
            {task.current_agent ? (
              <span className="inline-flex items-center gap-2">{isLive(task.status) && <LiveDot />}{AGENT_LABEL[task.current_agent] ?? task.current_agent}</span>
            ) : "—"}
          </Row>
          <Row icon={<Cpu />} label="Model"><span className="font-mono text-xs">{current?.model ?? "—"}</span></Row>
          <Row icon={<Hash />} label="Prompt">{current?.prompt_version ? `v${current.prompt_version}` : "—"}</Row>
          <Row icon={<Timer />} label="Elapsed"><span className="font-mono text-xs">{formatDuration(runMs)}</span></Row>
          <Row icon={<RefreshCcw />} label="Iterations">{task.coding_iterations} / {String(task.settings.max_coding_iterations ?? "—")}</Row>
          <Row icon={<RefreshCcw />} label="LLM retries">{retries}</Row>
          <Row icon={<GitBranch />} label="Base branch"><span className="font-mono text-xs">{task.base_branch}</span></Row>
        </div>
        <div className="pt-3">
          <div className="mb-1.5 flex justify-between text-xs">
            <span className="text-muted-foreground">Tokens</span>
            <span className="font-mono">{formatNumber(tokens)}{budget ? ` / ${formatNumber(budget)}` : ""}</span>
          </div>
          {budget ? <ProgressBar value={(tokens / budget) * 100} tone={tokens / budget > 0.9 ? "danger" : "primary"} /> : null}
          <div className="mt-2 grid grid-cols-2 gap-2 text-xs">
            <div className="rounded-md bg-muted px-2 py-1.5"><div className="text-muted-foreground">Input</div><div className="font-mono font-medium">{formatNumber(task.tokens.input)}</div></div>
            <div className="rounded-md bg-muted px-2 py-1.5"><div className="text-muted-foreground">Output</div><div className="font-mono font-medium">{formatNumber(task.tokens.output)}</div></div>
          </div>
        </div>
      </CardBody>
    </Card>
  );
}
