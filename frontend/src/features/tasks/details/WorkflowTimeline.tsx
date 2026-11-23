import { Check, CircleDashed, Hand, Loader2, MinusCircle, X } from "lucide-react";
import { Card, CardHeader } from "@/components/ui/card";
import type { Stage, Task } from "@/lib/types";
import { cn, elapsed, formatDuration } from "@/lib/utils";

const ICON = {
  pending: <CircleDashed className="size-4 text-slate-300" />,
  running: <Loader2 className="size-4 animate-spin text-primary" />,
  awaiting: <Hand className="size-4 text-warning" />,
  completed: <Check className="size-4 text-success" strokeWidth={3} />,
  failed: <X className="size-4 text-danger" strokeWidth={3} />,
  skipped: <MinusCircle className="size-4 text-slate-300" />,
};

const RING = {
  pending: "border-slate-200 bg-card",
  running: "border-primary bg-primary-soft",
  awaiting: "border-warning bg-warning-soft",
  completed: "border-success/40 bg-success-soft",
  failed: "border-danger/40 bg-danger-soft",
  skipped: "border-slate-200 bg-muted",
};

const LOOP_STAGES = new Set(["coding", "testing", "review"]);

function stageDuration(s: Stage): string | null {
  if (!s.started_at) return null;
  if (s.status === "running" || s.status === "awaiting") return formatDuration(elapsed(s.started_at));
  if (s.completed_at) return formatDuration(elapsed(s.started_at, s.completed_at));
  return null;
}

export function WorkflowTimeline({ task, selected, onSelect }: { task: Task; selected?: string | null; onSelect?: (stage: string) => void }) {
  const maxIterations = Number(task.settings.max_coding_iterations ?? 3);
  return (
    <Card>
      <CardHeader title="Workflow" description={`${task.progress}% complete`} />
      <ol className="px-3 pb-4" aria-label="Workflow stages">
        {task.stages.map((s, i) => {
          const last = i === task.stages.length - 1;
          const duration = stageDuration(s);
          const iteration = LOOP_STAGES.has(s.key) && s.iteration ? s.iteration : null;
          return (
            <li key={s.key} className="relative">
              {!last && <span className={cn("absolute left-[21px] top-9 h-[calc(100%-24px)] w-px", s.status === "completed" ? "bg-success/40" : "bg-border")} aria-hidden />}
              <button
                type="button"
                onClick={() => onSelect?.(s.key)}
                aria-current={s.status === "running" || s.status === "awaiting" ? "step" : undefined}
                className={cn("flex w-full items-start gap-3 rounded-md px-2 py-2 text-left transition-colors hover:bg-muted", selected === s.key && "bg-muted")}
              >
                <span className={cn("mt-0.5 flex size-7 shrink-0 items-center justify-center rounded-full border", RING[s.status] ?? RING.pending)}>
                  {ICON[s.status] ?? ICON.pending}
                </span>
                <span className="min-w-0 flex-1">
                  <span className="flex items-center justify-between gap-2">
                    <span className={cn("truncate text-sm font-medium", s.status === "pending" || s.status === "skipped" ? "text-muted-foreground" : "text-foreground")}>{s.label}</span>
                    {duration && <span className="shrink-0 font-mono text-[11px] text-muted-foreground">{duration}</span>}
                  </span>
                  <span className="block truncate text-xs text-muted-foreground">
                    {iteration ? `Iteration ${iteration} of ${maxIterations}` : null}
                    {iteration && s.detail ? " · " : null}
                    {s.status === "skipped" && !s.detail ? "Skipped" : s.detail}
                    {s.status === "awaiting" && !s.detail ? "Waiting for a decision" : null}
                  </span>
                </span>
              </button>
            </li>
          );
        })}
      </ol>
    </Card>
  );
}
