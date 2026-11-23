import { useQuery } from "@tanstack/react-query";
import { FileCode2, ShieldCheck } from "lucide-react";
import { useState } from "react";
import { Badge } from "@/components/ui/badge";
import { Card, CardBody, CardHeader } from "@/components/ui/card";
import { EmptyState, ErrorState, Skeleton } from "@/components/ui/feedback";
import { taskKeys } from "@/hooks/useTaskEventStream";
import { get } from "@/lib/api";
import { SEVERITY } from "@/lib/status";
import type { ReviewResponse, Severity, Task } from "@/lib/types";
import { cn } from "@/lib/utils";

const ORDER: Severity[] = ["critical", "high", "medium", "low", "info"];

export function ReviewTab({ task, onOpenFile }: { task: Task; onOpenFile?: (path: string, line?: number | null) => void }) {
  const { data, isLoading, error, refetch } = useQuery({ queryKey: taskKeys.review(task.id), queryFn: () => get<ReviewResponse>(`/tasks/${task.id}/review`) });
  const [severities, setSeverities] = useState<Set<Severity>>(new Set(ORDER));
  const [confirmedOnly, setConfirmedOnly] = useState(false);

  if (isLoading) return <Skeleton className="h-60" />;
  if (error) return <ErrorState error={error} retry={refetch} />;
  const review = data?.latest;
  if (!review) return <Card><EmptyState icon={<ShieldCheck />} title="No review yet" description="The Review Agent inspects the diff for correctness, security and maintainability after tests run." /></Card>;

  const findings = review.findings
    .filter((f) => severities.has(f.severity) && (!confirmedOnly || f.confirmed))
    .sort((a, b) => SEVERITY[b.severity].rank - SEVERITY[a.severity].rank);
  const toggle = (s: Severity) => setSeverities((cur) => { const n = new Set(cur); if (n.has(s)) n.delete(s); else n.add(s); return n; });

  return (
    <div className="space-y-5">
      <Card>
        <CardHeader title={`Code review · iteration ${review.iteration}`} description={review.summary}
          action={<Badge tone={review.status === "passed" ? "success" : "danger"}>{review.status === "passed" ? "Passed" : "Changes required"}</Badge>} />
        <CardBody className="flex flex-wrap items-center gap-2 pt-0">
          {ORDER.map((s) => (
            <button key={s} onClick={() => toggle(s)} aria-pressed={severities.has(s)}
              className={cn("rounded-full border px-3 py-1 text-xs font-medium transition-colors", severities.has(s) ? "border-primary/30 bg-primary-soft text-primary" : "text-muted-foreground")}>
              {SEVERITY[s].label} <span className="ml-1 font-mono">{review.counts[s] ?? 0}</span>
            </button>
          ))}
          <label className="ml-auto flex items-center gap-2 text-xs">
            <input type="checkbox" checked={confirmedOnly} onChange={(e) => setConfirmedOnly(e.target.checked)} className="accent-[hsl(var(--primary))]" />
            Confirmed only
          </label>
        </CardBody>
      </Card>

      {findings.length === 0 ? <Card><EmptyState title="No findings match the filters" /></Card> : (
        <div className="space-y-3">
          {findings.map((f) => (
            <Card key={f.id} className="overflow-hidden">
              <div className={cn("border-l-4 px-5 py-4", f.severity === "critical" || f.severity === "high" ? "border-l-danger" : f.severity === "medium" ? "border-l-warning" : "border-l-info")}>
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <div className="min-w-0">
                    <div className="flex flex-wrap items-center gap-2">
                      <Badge tone={SEVERITY[f.severity].tone}>{SEVERITY[f.severity].label}</Badge>
                      <Badge tone="outline">{f.category}</Badge>
                      <Badge tone={f.confirmed ? "primary" : "neutral"}>{f.confirmed ? "Confirmed" : "Potential"}</Badge>
                    </div>
                    <div className="mt-2 font-medium">{f.title}</div>
                  </div>
                  {f.file_path && (
                    <button onClick={() => onOpenFile?.(f.file_path!, f.line_number)} className="inline-flex items-center gap-1.5 rounded-md border px-2 py-1 font-mono text-xs hover:bg-muted">
                      <FileCode2 className="size-3.5" />{f.file_path}{f.line_number ? `:${f.line_number}` : ""}
                    </button>
                  )}
                </div>
                <p className="mt-2 text-sm text-muted-foreground">{f.description}</p>
                {f.evidence && <pre className="mt-2 overflow-x-auto rounded-md bg-muted px-3 py-2 font-mono text-xs">{f.evidence}</pre>}
                {f.recommendation && <div className="mt-2 text-sm"><span className="font-medium">Recommendation: </span>{f.recommendation}</div>}
              </div>
            </Card>
          ))}
        </div>
      )}
    </div>
  );
}
