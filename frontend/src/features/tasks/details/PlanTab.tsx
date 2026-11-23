import { useQuery } from "@tanstack/react-query";
import { AlertTriangle, CheckCircle2, GripVertical, Pencil, Plus, RotateCcw, Trash2 } from "lucide-react";
import { useEffect, useState } from "react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardBody, CardHeader } from "@/components/ui/card";
import { EmptyState, ErrorState, Skeleton } from "@/components/ui/feedback";
import { Input, Textarea } from "@/components/ui/form";
import { ApprovalActions } from "@/features/approvals/ApprovalActions";
import { taskKeys } from "@/hooks/useTaskEventStream";
import { get } from "@/lib/api";
import type { ImplementationPlan, PlanResponse, Task } from "@/lib/types";
import { formatDateTime, humanize } from "@/lib/utils";

function stepStatus(task: Task, index: number, total: number): { label: string; tone: "success" | "primary" | "neutral" } {
  const coding = task.stages.find((s) => s.key === "coding");
  if (task.status === "completed" || coding?.status === "completed") return { label: "Done", tone: "success" };
  if (coding?.status === "running") return index < Math.ceil(total / 2) ? { label: "In progress", tone: "primary" } : { label: "Planned", tone: "neutral" };
  return { label: "Planned", tone: "neutral" };
}

export function PlanTab({ task }: { task: Task }) {
  const { data, isLoading, error, refetch } = useQuery({ queryKey: taskKeys.plan(task.id), queryFn: () => get<PlanResponse>(`/tasks/${task.id}/plan`) });
  const pending = task.pending_approval?.approval_type === "implementation_plan" ? task.pending_approval : null;
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState<ImplementationPlan | null>(null);

  useEffect(() => {
    if (!editing) setDraft(data?.plan ? structuredClone(data.plan) : null);
  }, [data?.plan, editing]);

  if (isLoading) return <Skeleton className="h-72" />;
  if (error) return <ErrorState error={error} retry={refetch} />;
  if (!data?.plan || !draft) return <Card><EmptyState title="No plan yet" description="The Planning Agent creates the implementation plan after analysis completes." /></Card>;

  const plan = editing ? draft : data.plan;
  const edited = editing && JSON.stringify(draft) !== JSON.stringify(data.plan);
  const updateStep = (i: number, patch: Partial<ImplementationPlan["steps"][number]>) =>
    setDraft((d) => d && { ...d, steps: d.steps.map((s, j) => (j === i ? { ...s, ...patch } : s)) });
  const valid = draft.steps.length > 0 && draft.steps.every((s) => s.description.trim()) && draft.summary.trim();

  return (
    <div className="space-y-5">
      {pending && (
        <div className="flex flex-wrap items-center justify-between gap-4 rounded-lg border border-warning/30 bg-warning-soft px-4 py-3">
          <div className="text-sm">
            <div className="font-semibold">This plan is waiting for your approval</div>
            <div className="text-xs text-muted-foreground">You can edit steps before approving. Agents will not touch the repository until it is approved.</div>
          </div>
          <div className="flex items-center gap-2">
            {!editing ? <Button size="sm" onClick={() => setEditing(true)}><Pencil /> Edit plan</Button>
              : <Button size="sm" variant="ghost" onClick={() => setEditing(false)}><RotateCcw /> Discard edits</Button>}
            <ApprovalActions approval={pending} size="sm" editedPlan={edited && valid ? draft : undefined} />
          </div>
        </div>
      )}

      <Card>
        <CardHeader
          title={`Implementation plan v${data.version}`}
          description={data.versions.length > 1 ? `${data.versions.length} versions · updated ${formatDateTime(data.versions[0]?.updated_at)}` : `Updated ${formatDateTime(data.versions[0]?.updated_at)}`}
        />
        <CardBody className="space-y-5">
          {editing ? (
            <Textarea aria-label="Plan summary" value={draft.summary} onChange={(e) => setDraft({ ...draft, summary: e.target.value })} className="min-h-[60px]" />
          ) : <p className="text-sm">{plan.summary}</p>}

          <div className="overflow-hidden rounded-md border">
            <table className="w-full text-sm">
              <thead className="bg-muted/60 text-left text-xs text-muted-foreground">
                <tr><th className="w-12 px-3 py-2 font-medium">#</th><th className="px-3 py-2 font-medium">Step</th><th className="px-3 py-2 font-medium">Files</th><th className="w-28 px-3 py-2 font-medium">Status</th>{editing && <th className="w-10" />}</tr>
              </thead>
              <tbody className="divide-y">
                {plan.steps.map((s, i) => {
                  const st = stepStatus(task, i, plan.steps.length);
                  return (
                    <tr key={i} className="align-top">
                      <td className="px-3 py-2.5 font-mono text-xs text-muted-foreground">{editing ? <GripVertical className="size-4" /> : s.step}</td>
                      <td className="px-3 py-2.5">
                        {editing ? (
                          <div className="space-y-1.5">
                            <Textarea aria-label={`Step ${i + 1} description`} value={s.description} onChange={(e) => updateStep(i, { description: e.target.value })} className="min-h-[52px]" />
                            <Input aria-label={`Step ${i + 1} expected result`} placeholder="Expected result" value={s.expected_result} onChange={(e) => updateStep(i, { expected_result: e.target.value })} />
                          </div>
                        ) : (
                          <>
                            <div>{s.description}</div>
                            {s.expected_result && <div className="mt-0.5 text-xs text-muted-foreground">→ {s.expected_result}</div>}
                          </>
                        )}
                      </td>
                      <td className="px-3 py-2.5">
                        {editing ? (
                          <Input aria-label={`Step ${i + 1} files`} value={s.files.join(", ")} onChange={(e) => updateStep(i, { files: e.target.value.split(",").map((f) => f.trim()).filter(Boolean) })} />
                        ) : (
                          <div className="flex flex-wrap gap-1">{s.files.map((f) => <code key={f} className="rounded bg-muted px-1.5 py-0.5 text-xs">{f}</code>)}</div>
                        )}
                      </td>
                      <td className="px-3 py-2.5"><Badge tone={st.tone}>{st.label}</Badge></td>
                      {editing && (
                        <td className="px-2 py-2.5">
                          <button aria-label={`Remove step ${i + 1}`} className="rounded p-1 text-muted-foreground hover:bg-danger-soft hover:text-danger"
                            onClick={() => setDraft({ ...draft, steps: draft.steps.filter((_, j) => j !== i).map((x, j) => ({ ...x, step: j + 1 })) })}>
                            <Trash2 className="size-4" />
                          </button>
                        </td>
                      )}
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
          {editing && (
            <Button size="sm" variant="ghost" onClick={() => setDraft({ ...draft, steps: [...draft.steps, { step: draft.steps.length + 1, description: "", files: [], expected_result: "" }] })}>
              <Plus /> Add step
            </Button>
          )}

          <div className="grid gap-5 md:grid-cols-2">
            <div>
              <div className="mb-2 text-xs font-semibold uppercase tracking-wide text-muted-foreground">Risks</div>
              {plan.risks.length ? <ul className="space-y-1.5">{plan.risks.map((r, i) => <li key={i} className="flex gap-2 text-sm"><AlertTriangle className="mt-0.5 size-4 shrink-0 text-warning" />{r}</li>)}</ul>
                : <p className="text-xs text-muted-foreground">No risks identified.</p>}
            </div>
            <div>
              <div className="mb-2 text-xs font-semibold uppercase tracking-wide text-muted-foreground">Acceptance criteria</div>
              {plan.acceptance_criteria.length ? <ul className="space-y-1.5">{plan.acceptance_criteria.map((r, i) => <li key={i} className="flex gap-2 text-sm"><CheckCircle2 className="mt-0.5 size-4 shrink-0 text-success" />{r}</li>)}</ul>
                : <p className="text-xs text-muted-foreground">None specified.</p>}
            </div>
          </div>
          {plan.test_strategy && <div className="rounded-md bg-muted px-3 py-2 text-sm"><span className="font-medium">Test strategy: </span>{plan.test_strategy}</div>}
        </CardBody>
      </Card>

      {data.approvals.length > 0 && (
        <Card>
          <CardHeader title="Approval history" />
          <CardBody className="space-y-2 pt-0">
            {data.approvals.map((a) => (
              <div key={a.id} className="flex items-start justify-between gap-3 rounded-md border px-3 py-2 text-sm">
                <div>
                  <div className="font-medium">{a.title}</div>
                  {a.decision?.comment ? <div className="mt-0.5 text-xs text-muted-foreground">“{String(a.decision.comment)}” — {String(a.decision.decided_by ?? "")}</div> : null}
                </div>
                <Badge tone={a.status === "approved" ? "success" : a.status === "pending" ? "warning" : a.status === "rejected" ? "danger" : "neutral"}>{humanize(a.status)}</Badge>
              </div>
            ))}
          </CardBody>
        </Card>
      )}
    </div>
  );
}
