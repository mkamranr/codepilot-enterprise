import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation, useQuery } from "@tanstack/react-query";
import { Check, ChevronLeft, ChevronRight, Lock, Search } from "lucide-react";
import { useEffect, useState, type ReactNode } from "react";
import { Controller, useForm } from "react-hook-form";
import { useNavigate } from "react-router-dom";
import { z } from "zod";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogTrigger } from "@/components/ui/dialog";
import { ErrorState, Spinner } from "@/components/ui/feedback";
import { Field, Input, Select, Switch, Textarea } from "@/components/ui/form";
import { get, post } from "@/lib/api";
import { TASK_TYPE_LABEL } from "@/lib/status";
import type { EffectivePolicy, Issue, Page, Project, Task } from "@/lib/types";
import { cn } from "@/lib/utils";

const schema = z.object({
  gitlab_project_id: z.number({ required_error: "Select a project" }).int().positive("Select a project"),
  task_type: z.string().min(1),
  issue_iid: z.number().int().positive().nullable(),
  title: z.string().trim().min(3, "At least 3 characters").max(500),
  description: z.string().max(50_000),
  expected_outcome: z.string().max(10_000),
  acceptance_criteria: z.string(),
  base_branch: z.string().min(1, "Select a base branch"),
  execution_mode: z.string(),
  require_plan_approval: z.boolean(),
  require_code_review: z.boolean(),
  require_mr_approval: z.boolean(),
  max_coding_iterations: z.number().int().min(1).max(20),
});
type FormValues = z.infer<typeof schema>;

const STEPS = ["Project", "Task", "Branch", "Governance", "Review"] as const;
const STEP_FIELDS: (keyof FormValues)[][] = [["gitlab_project_id"], ["task_type", "title", "description"], ["base_branch"], [], []];

const MODES: Record<string, string> = {
  assisted: "Every stage waits for your approval.",
  supervised: "Approve the plan and the merge request; agents handle the rest.",
  autonomous: "Agents run end-to-end; only mandatory approvals apply.",
};

export function CreateTaskDialog({ trigger, project, issue }: { trigger: ReactNode; project?: Pick<Project, "gitlab_project_id" | "path_with_namespace" | "default_branch">; issue?: Pick<Issue, "iid" | "title" | "description"> }) {
  const [open, setOpen] = useState(false);
  const [step, setStep] = useState(project ? 1 : 0);
  const navigate = useNavigate();
  const form = useForm<FormValues>({
    resolver: zodResolver(schema),
    defaultValues: {
      gitlab_project_id: project?.gitlab_project_id ?? 0, task_type: "bug_fix", issue_iid: issue?.iid ?? null,
      title: issue?.title ?? "", description: issue?.description ?? "", expected_outcome: "", acceptance_criteria: "",
      base_branch: project?.default_branch ?? "", execution_mode: "supervised", require_plan_approval: true,
      require_code_review: true, require_mr_approval: true, max_coding_iterations: 3,
    },
  });
  const { register, control, watch, setValue, trigger: validate, formState: { errors } } = form;
  const projectId = watch("gitlab_project_id");
  const mode = watch("execution_mode");

  const [projectSearch, setProjectSearch] = useState("");
  const projects = useQuery({
    queryKey: ["projects", "picker", projectSearch], enabled: open && !project,
    queryFn: () => get<Page<Project>>("/gitlab/projects", { search: projectSearch, per_page: 20, min_access_level: 30 }),
  });
  const selectedProject = project ?? projects.data?.items.find((p) => p.gitlab_project_id === projectId);
  const branches = useQuery({
    queryKey: ["projects", projectId, "branches"], enabled: open && projectId > 0,
    queryFn: () => get<Page<{ name: string; default: boolean; protected: boolean }>>(`/gitlab/projects/${projectId}/branches`),
  });
  const issues = useQuery({
    queryKey: ["projects", projectId, "issues", "open"], enabled: open && projectId > 0 && !issue,
    queryFn: () => get<Page<Issue>>(`/gitlab/projects/${projectId}/issues`, { per_page: 50 }),
  });
  const policy = useQuery({
    queryKey: ["policies", projectId], enabled: open && projectId > 0,
    queryFn: () => get<EffectivePolicy>("/policies/effective", { gitlab_project_id: projectId }),
  });

  useEffect(() => {
    const def = branches.data?.items.find((b) => b.default)?.name ?? selectedProject?.default_branch;
    if (def && !form.getValues("base_branch")) setValue("base_branch", def);
  }, [branches.data, selectedProject, form, setValue]);
  useEffect(() => {
    const wf = policy.data?.workflow;
    if (!wf) return;
    setValue("max_coding_iterations", Number(wf.max_coding_iterations ?? 3));
    if (wf.default_execution_mode && policy.data!.available_execution_modes.includes(wf.default_execution_mode)) setValue("execution_mode", wf.default_execution_mode);
  }, [policy.data, setValue]);

  const locked = new Set(policy.data?.locked ?? []);
  const modeLocks = (key: "require_plan_approval" | "require_code_review" | "require_mr_approval") => locked.has(key) || mode === "assisted";

  const create = useMutation({
    mutationFn: (v: FormValues) => post<Task>("/tasks", {
      gitlab_project_id: v.gitlab_project_id, task_type: v.task_type, issue_iid: v.issue_iid, title: v.title,
      description: v.description, expected_outcome: v.expected_outcome || null, base_branch: v.base_branch,
      acceptance_criteria: v.acceptance_criteria.split("\n").map((s) => s.trim()).filter(Boolean),
      options: mode === "supervised" ? {
        execution_mode: v.execution_mode, require_plan_approval: v.require_plan_approval, require_code_review: v.require_code_review,
        require_mr_approval: v.require_mr_approval, max_coding_iterations: v.max_coding_iterations,
      } : { execution_mode: v.execution_mode, max_coding_iterations: v.max_coding_iterations },
    }),
    onSuccess: (task) => { setOpen(false); navigate(`/tasks/${task.id}`); },
  });

  const next = async () => {
    if (await validate(STEP_FIELDS[step])) setStep((s) => Math.min(s + 1, STEPS.length - 1));
  };
  const v = watch();

  return (
    <Dialog open={open} onOpenChange={(o) => { setOpen(o); if (!o) { setStep(project ? 1 : 0); create.reset(); } }}>
      <DialogTrigger asChild>{trigger}</DialogTrigger>
      <DialogContent title="New engineering task" className="max-w-3xl"
        footer={<>
          <Button onClick={() => (step === (project ? 1 : 0) ? setOpen(false) : setStep(step - 1))}>{step === (project ? 1 : 0) ? "Cancel" : <><ChevronLeft /> Back</>}</Button>
          {step < STEPS.length - 1 ? <Button variant="primary" onClick={next}>Next <ChevronRight /></Button>
            : <Button variant="primary" loading={create.isPending} onClick={form.handleSubmit((vals) => create.mutate(vals))}>Start task</Button>}
        </>}>
        <div className="grid gap-6 md:grid-cols-[180px_1fr]">
          <ol className="space-y-1 border-r pr-4" aria-label="Steps">
            {STEPS.map((s, i) => (
              <li key={s} className={cn("flex items-center gap-2.5 rounded-md px-2 py-1.5 text-sm", i === step ? "bg-primary-soft font-medium text-primary" : i < step ? "text-foreground" : "text-muted-foreground")}>
                <span className={cn("flex size-5 items-center justify-center rounded-full border text-[11px]", i < step ? "border-success bg-success text-white" : i === step ? "border-primary bg-primary text-white" : "")}>
                  {i < step ? <Check className="size-3" strokeWidth={3} /> : i + 1}
                </span>
                {s}
              </li>
            ))}
          </ol>
          <div className="min-h-[340px] space-y-4">
            {step === 0 && (
              <>
                <div className="relative">
                  <Search className="absolute left-2.5 top-2.5 size-4 text-muted-foreground" />
                  <Input placeholder="Search projects you can write to…" className="pl-8" value={projectSearch} onChange={(e) => setProjectSearch(e.target.value)} autoFocus />
                </div>
                <div className="max-h-72 space-y-1 overflow-y-auto">
                  {projects.isLoading && <Spinner />}
                  {projects.error && <ErrorState error={projects.error} />}
                  {projects.data?.items.map((p) => (
                    <button key={p.gitlab_project_id} type="button" onClick={() => { setValue("gitlab_project_id", p.gitlab_project_id, { shouldValidate: true }); setValue("base_branch", p.default_branch ?? ""); }}
                      disabled={p.access_level < 30}
                      className={cn("flex w-full items-center justify-between gap-3 rounded-md border px-3 py-2 text-left disabled:opacity-50", projectId === p.gitlab_project_id ? "border-primary bg-primary-soft" : "hover:bg-muted")}>
                      <span className="min-w-0"><span className="block truncate font-medium">{p.path_with_namespace}</span><span className="block truncate text-xs text-muted-foreground">{p.description ?? "No description"}</span></span>
                      <Badge tone={p.access_level >= 30 ? "outline" : "neutral"}>{p.access_level_name}</Badge>
                    </button>
                  ))}
                </div>
                {errors.gitlab_project_id && <p className="text-xs text-danger">{errors.gitlab_project_id.message}</p>}
              </>
            )}
            {step === 1 && (
              <>
                <div className="grid gap-4 sm:grid-cols-2">
                  <Field label="Task type"><Select {...register("task_type")}>{Object.entries(TASK_TYPE_LABEL).map(([k, l]) => <option key={k} value={k}>{l}</option>)}</Select></Field>
                  <Field label="GitLab issue" hint="Optional — agents read the issue and its comments.">
                    <Controller control={control} name="issue_iid" render={({ field }) => (
                      <Select value={field.value ?? ""} disabled={Boolean(issue)} onChange={(e) => {
                        const iid = e.target.value ? Number(e.target.value) : null;
                        field.onChange(iid);
                        const it = issues.data?.items.find((x) => x.iid === iid);
                        if (it && !form.getValues("title")) setValue("title", it.title);
                      }}>
                        <option value="">No issue</option>
                        {issue && <option value={issue.iid}>#{issue.iid} {issue.title}</option>}
                        {issues.data?.items.map((i) => <option key={i.iid} value={i.iid}>#{i.iid} {i.title}</option>)}
                      </Select>
                    )} />
                  </Field>
                </div>
                <Field label="Title" required error={errors.title?.message}><Input {...register("title")} placeholder="e.g. Fix negative invoice totals for large discounts" /></Field>
                <Field label="Description"><Textarea {...register("description")} placeholder="What should change and why?" /></Field>
                <Field label="Expected outcome"><Input {...register("expected_outcome")} /></Field>
                <Field label="Acceptance criteria" hint="One per line."><Textarea {...register("acceptance_criteria")} className="min-h-[64px]" /></Field>
              </>
            )}
            {step === 2 && (
              <>
                <Field label="Base branch" required error={errors.base_branch?.message} hint="Agents create a new working branch from this branch. Protected branches are never modified directly.">
                  <Select {...register("base_branch")}>
                    <option value="">Select…</option>
                    {branches.data?.items.map((b) => <option key={b.name} value={b.name}>{b.name}{b.default ? " (default)" : ""}{b.protected ? " 🔒" : ""}</option>)}
                  </Select>
                </Field>
                <div className="rounded-md bg-muted px-3 py-2 text-xs text-muted-foreground">
                  Working branch prefix: <code>{String(policy.data?.workflow.branch_prefix ?? "ai-agent/")}</code> · Protected patterns: {(policy.data?.security.protected_branch_patterns ?? []).join(", ") || "—"}
                </div>
              </>
            )}
            {step === 3 && (
              <>
                <div className="grid gap-2">
                  {(policy.data?.available_execution_modes ?? ["assisted", "supervised"]).map((m) => (
                    <label key={m} className={cn("flex cursor-pointer items-start gap-3 rounded-md border px-3 py-2.5", mode === m && "border-primary bg-primary-soft")}>
                      <input type="radio" value={m} {...register("execution_mode")} className="mt-1 accent-[hsl(var(--primary))]" />
                      <span><span className="block font-medium capitalize">{m}</span><span className="text-xs text-muted-foreground">{MODES[m]}</span></span>
                    </label>
                  ))}
                </div>
                {mode === "supervised" && (
                  <div className="divide-y rounded-md border px-3">
                    {(["require_plan_approval", "require_code_review", "require_mr_approval"] as const).map((k) => (
                      <Controller key={k} control={control} name={k} render={({ field }) => (
                        <Switch checked={locked.has(k) ? true : field.value} onChange={field.onChange} locked={modeLocks(k)}
                          label={{ require_plan_approval: "Require plan approval", require_code_review: "Automated code review", require_mr_approval: "Require merge request approval" }[k]} />
                      )} />
                    ))}
                  </div>
                )}
                {mode !== "supervised" && <p className="flex items-center gap-1.5 text-xs text-muted-foreground"><Lock className="size-3.5" />Approval gates are determined by the {mode} mode and organization policy.</p>}
                <Field label="Max coding iterations" hint="Bounded fix loop; when exhausted, the task asks a human.">
                  <Input type="number" min={1} max={20} {...register("max_coding_iterations", { valueAsNumber: true })} className="w-28" />
                </Field>
              </>
            )}
            {step === 4 && (
              <div className="space-y-3 text-sm">
                <h4 className="font-semibold">Review</h4>
                <dl className="grid grid-cols-[140px_1fr] gap-x-4 gap-y-2">
                  <dt className="text-muted-foreground">Project</dt><dd>{selectedProject?.path_with_namespace}</dd>
                  <dt className="text-muted-foreground">Type</dt><dd>{TASK_TYPE_LABEL[v.task_type]}</dd>
                  <dt className="text-muted-foreground">Issue</dt><dd>{v.issue_iid ? `#${v.issue_iid}` : "—"}</dd>
                  <dt className="text-muted-foreground">Title</dt><dd>{v.title}</dd>
                  <dt className="text-muted-foreground">Base branch</dt><dd><code>{v.base_branch}</code></dd>
                  <dt className="text-muted-foreground">Mode</dt><dd className="capitalize">{v.execution_mode}</dd>
                  <dt className="text-muted-foreground">Iterations</dt><dd>{v.max_coding_iterations}</dd>
                </dl>
                {locked.size > 0 && <p className="text-xs text-muted-foreground">Mandatory by policy: {[...locked].map((l) => l.replace(/_/g, " ")).join(", ")}.</p>}
                {create.error && <ErrorState error={create.error} />}
              </div>
            )}
          </div>
        </div>
      </DialogContent>
    </Dialog>
  );
}
