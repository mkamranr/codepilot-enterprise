import { useQuery } from "@tanstack/react-query";
import { CheckCircle2, ChevronDown, ChevronRight, Clock, FlaskConical, MinusCircle, Terminal, XCircle } from "lucide-react";
import { useState } from "react";
import { Badge } from "@/components/ui/badge";
import { Card, CardBody, CardHeader } from "@/components/ui/card";
import { EmptyState, ErrorState, Skeleton } from "@/components/ui/feedback";
import { taskKeys } from "@/hooks/useTaskEventStream";
import { get } from "@/lib/api";
import type { Task, TestRun } from "@/lib/types";
import { cn, formatDuration } from "@/lib/utils";

const RUN_TONE = { passed: "success", failed: "danger", error: "danger", timeout: "warning" } as const;

function CaseIcon({ status }: { status: string }) {
  if (status === "passed") return <CheckCircle2 className="size-4 text-success" />;
  if (status === "skipped") return <MinusCircle className="size-4 text-muted-foreground" />;
  return <XCircle className="size-4 text-danger" />;
}

function RunCard({ run }: { run: TestRun }) {
  const [showLog, setShowLog] = useState(false);
  const [open, setOpen] = useState<string | null>(null);
  const failing = run.cases.filter((c) => c.status === "failed" || c.status === "error");
  const ordered = [...failing, ...run.cases.filter((c) => !failing.includes(c))];
  return (
    <Card>
      <div className="flex flex-wrap items-center justify-between gap-3 border-b px-5 py-3">
        <div className="flex min-w-0 items-center gap-3">
          <Terminal className="size-4 text-muted-foreground" />
          <code className="truncate text-sm">{run.command}</code>
          <Badge tone="outline">{run.profile}</Badge>
          <Badge tone="outline" className="capitalize">{run.kind}</Badge>
        </div>
        <div className="flex items-center gap-3 text-xs">
          <span className="text-success">{run.passed} passed</span>
          <span className={run.failed ? "font-semibold text-danger" : "text-muted-foreground"}>{run.failed} failed</span>
          <span className="text-muted-foreground">{run.skipped} skipped</span>
          <span className="flex items-center gap-1 text-muted-foreground"><Clock className="size-3" />{formatDuration(run.duration_ms)}</span>
          <Badge tone={RUN_TONE[run.status as keyof typeof RUN_TONE] ?? "neutral"} className="capitalize">{run.status}</Badge>
        </div>
      </div>
      <CardBody className="space-y-3 pt-3">
        {run.analysis?.summary && (
          <div className="rounded-md bg-primary-soft px-3 py-2 text-sm">
            <div className="text-xs font-semibold text-primary">Testing Agent analysis</div>
            <div>{run.analysis.summary}</div>
            {run.analysis.failures?.map((f, i) => (
              <div key={i} className="mt-1.5 text-xs"><b>{f.check}:</b> {f.cause}{f.suggested_fix ? <span className="text-muted-foreground"> → {f.suggested_fix}</span> : null}</div>
            ))}
          </div>
        )}
        {ordered.length > 0 ? (
          <div className="divide-y rounded-md border">
            {ordered.slice(0, 300).map((c, i) => {
              const key = `${c.classname}.${c.name}.${i}`;
              const expandable = Boolean(c.message || c.details);
              return (
                <div key={key}>
                  <button type="button" disabled={!expandable} onClick={() => setOpen(open === key ? null : key)}
                    className={cn("flex w-full items-center gap-2 px-3 py-2 text-left text-sm", expandable && "hover:bg-muted")}>
                    {expandable ? (open === key ? <ChevronDown className="size-3.5" /> : <ChevronRight className="size-3.5" />) : <span className="w-3.5" />}
                    <CaseIcon status={c.status} />
                    <span className="min-w-0 flex-1 truncate"><span className="text-muted-foreground">{c.classname ? `${c.classname} › ` : ""}</span>{c.name}</span>
                    <span className="font-mono text-xs text-muted-foreground">{formatDuration(c.duration_ms)}</span>
                  </button>
                  {open === key && (
                    <div className="border-t bg-slate-950 px-4 py-3 font-mono text-xs text-slate-100">
                      {c.message && <div className="mb-2 text-red-300">{c.message}</div>}
                      <pre className="max-h-80 overflow-auto whitespace-pre-wrap">{c.details}</pre>
                    </div>
                  )}
                </div>
              );
            })}
          </div>
        ) : <p className="text-xs text-muted-foreground">No structured test results (JUnit) were produced; see the raw log.</p>}
        <button className="flex items-center gap-1 text-xs font-medium text-primary" onClick={() => setShowLog((v) => !v)}>
          {showLog ? <ChevronDown className="size-3.5" /> : <ChevronRight className="size-3.5" />} Raw output (secrets redacted)
        </button>
        {showLog && <pre className="max-h-96 overflow-auto rounded-md bg-slate-950 p-4 font-mono text-xs leading-relaxed text-slate-100">{run.output || "(no output)"}</pre>}
      </CardBody>
    </Card>
  );
}

export function TestsTab({ task }: { task: Task }) {
  const { data, isLoading, error, refetch } = useQuery({ queryKey: taskKeys.tests(task.id), queryFn: () => get<TestRun[]>(`/tasks/${task.id}/tests`) });
  if (isLoading) return <Skeleton className="h-60" />;
  if (error) return <ErrorState error={error} retry={refetch} />;
  if (!data?.length) {
    const stage = task.stages.find((s) => s.key === "testing");
    return <Card><EmptyState icon={<FlaskConical />} title={stage?.status === "skipped" ? "Tests were skipped" : "No test runs yet"}
      description={stage?.detail ?? "Tests run in isolated sandbox containers (no network, non-root, resource-limited) after coding."} /></Card>;
  }
  const iterations = [...new Set(data.map((r) => r.iteration))].sort((a, b) => b - a);
  return (
    <div className="space-y-6">
      {iterations.map((it) => {
        const runs = data.filter((r) => r.iteration === it);
        const ok = runs.every((r) => r.status === "passed");
        return (
          <section key={it} className="space-y-3">
            <div className="flex items-center gap-2">
              <h3 className="text-sm font-semibold">Iteration {it}</h3>
              <Badge tone={ok ? "success" : "danger"}>{ok ? "All checks passed" : "Checks failing"}</Badge>
            </div>
            {runs.map((r) => <RunCard key={r.id} run={r} />)}
          </section>
        );
      })}
    </div>
  );
}

export function TestsSummaryCard({ runs }: { runs: TestRun[] }) {
  return <CardHeader title="Tests" description={`${runs.length} runs`} />;
}
