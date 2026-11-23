// "New Project": add a GitLab repository to the user's CodePilot workspace (pin + optional favourite).
// Access is always checked against the user's own GitLab permissions; nothing is created in GitLab.
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowRight, Check, Lock, Search, X } from "lucide-react";
import { useState, type ReactNode } from "react";
import { useNavigate } from "react-router-dom";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Dialog, DialogTrigger } from "@/components/ui/dialog";
import { ErrorState, Spinner } from "@/components/ui/feedback";
import { Input, Switch } from "@/components/ui/form";
import { StepperDialogContent } from "@/components/ui/stepper-dialog";
import { GitLabMark } from "@/components/ui/visuals";
import { get, post } from "@/lib/api";
import type { EffectivePolicy, Page, Project } from "@/lib/types";
import { cn } from "@/lib/utils";

const STEPS = ["Select Repository", "Configure Settings", "Review & Create"] as const;

export function AddProjectDialog({ trigger }: { trigger: ReactNode }) {
  const [open, setOpen] = useState(false);
  const [step, setStep] = useState(0);
  const [search, setSearch] = useState("");
  const [selected, setSelected] = useState<Project | null>(null);
  const [favorite, setFavorite] = useState(false);
  const qc = useQueryClient();
  const navigate = useNavigate();

  const projects = useQuery({
    queryKey: ["projects", "picker", search],
    queryFn: () => get<Page<Project>>("/gitlab/projects", { search, per_page: 20 }),
    enabled: open && step === 0,
  });
  const policy = useQuery({
    queryKey: ["policy", selected?.gitlab_project_id],
    queryFn: () => get<EffectivePolicy>("/policies/effective", { gitlab_project_id: selected!.gitlab_project_id }),
    enabled: open && step > 0 && Boolean(selected),
  });
  const add = useMutation({
    mutationFn: () => post(`/gitlab/projects/${selected!.gitlab_project_id}/preferences`, { pinned: true, favorite }),
    onSuccess: async () => {
      await qc.invalidateQueries({ queryKey: ["projects"] });
      setOpen(false);
      navigate(`/projects/${selected!.gitlab_project_id}`);
    },
  });

  const reset = () => { setStep(0); setSelected(null); setFavorite(false); setSearch(""); add.reset(); };
  const canWrite = (selected?.access_level ?? 0) >= 30;

  return (
    <Dialog open={open} onOpenChange={(o) => { setOpen(o); if (!o) reset(); }}>
      <DialogTrigger asChild>{trigger}</DialogTrigger>
      <StepperDialogContent
        title="Create New Project" steps={STEPS} step={step}
        heading={["Connect your GitLab repository", "Configure project settings", "Review & create"][step]}
        description={[
          "Choose a repository from your GitLab instance. Only repositories you can access are listed.",
          "Workspace preferences for this project. Governance policies are inherited from your organization.",
          "The project is added to your workspace; you can start engineering tasks right away.",
        ][step]}
        aside={<div className="flex items-center gap-2 rounded-lg border bg-card p-3 text-xs text-muted-foreground"><GitLabMark className="size-6" />Uses your own GitLab permissions — no shared tokens.</div>}
        footer={<>
          <Button onClick={() => (step === 0 ? setOpen(false) : setStep(step - 1))}>{step === 0 ? "Cancel" : "Back"}</Button>
          {step < 2
            ? <Button variant="primary" disabled={!selected} onClick={() => setStep(step + 1)}>Next <ArrowRight /></Button>
            : <Button variant="primary" loading={add.isPending} onClick={() => add.mutate()}><Check /> Create project</Button>}
        </>}
      >
        {step === 0 && (
          <>
            <div className="relative">
              <Search className="absolute left-3 top-2.5 size-4 text-muted-foreground" />
              <Input autoFocus placeholder="Search repositories..." className="pl-9" value={search} onChange={(e) => setSearch(e.target.value)} />
            </div>
            <div className="max-h-[320px] divide-y overflow-y-auto rounded-lg border">
              {projects.isLoading && <div className="p-4"><Spinner /></div>}
              {projects.error && <div className="p-3"><ErrorState error={projects.error} /></div>}
              {projects.data?.items.length === 0 && <div className="p-6 text-center text-sm text-muted-foreground">No repositories match.</div>}
              {projects.data?.items.map((p) => {
                const active = selected?.gitlab_project_id === p.gitlab_project_id;
                return (
                  <button key={p.gitlab_project_id} type="button" onClick={() => setSelected(active ? null : p)}
                    className={cn("flex w-full items-center gap-3 px-4 py-3 text-left transition-colors", active ? "bg-primary-soft" : "hover:bg-muted/60")}>
                    <GitLabMark className="size-6" />
                    <span className="min-w-0 flex-1">
                      <span className="block truncate text-sm font-semibold">{p.path_with_namespace}</span>
                      <span className="block truncate text-xs text-muted-foreground">{p.description || "No description"}</span>
                    </span>
                    {p.pinned && <Badge tone="primary">In workspace</Badge>}
                    {active ? <X className="size-4 text-primary" /> : <Badge tone="outline">{p.access_level_name}</Badge>}
                  </button>
                );
              })}
            </div>
          </>
        )}
        {step === 1 && selected && (
          <>
            <div className="flex items-center gap-3 rounded-lg border px-4 py-3">
              <GitLabMark className="size-7" />
              <div className="min-w-0 flex-1"><div className="truncate font-semibold">{selected.path_with_namespace}</div>
                <div className="text-xs text-muted-foreground">Default branch <code>{selected.default_branch ?? "—"}</code> · your access: {selected.access_level_name}</div></div>
            </div>
            {!canWrite && <div className="flex items-start gap-2 rounded-lg bg-warning-soft px-3 py-2 text-xs text-warning"><Lock className="mt-0.5 size-3.5 shrink-0" />You have read-only access. You can browse this project, but engineering tasks need Developer access in GitLab.</div>}
            <div className="divide-y rounded-lg border px-4">
              <Switch checked label="Add to my workspace" description="Pinned projects appear on the Projects page with live task status." disabled onChange={() => undefined} />
              <Switch checked={favorite} onChange={setFavorite} label="Mark as favorite" description="Favorites are listed first in pickers." />
            </div>
            <div className="rounded-lg bg-muted/60 px-4 py-3 text-xs text-muted-foreground">
              {policy.isLoading ? <Spinner /> : policy.data ? (
                <>Inherited governance: execution modes <b className="text-foreground">{policy.data.available_execution_modes.join(", ")}</b> ·
                  max {policy.data.workflow.max_coding_iterations} coding iterations · mandatory: <b className="text-foreground">{policy.data.workflow.mandatory.map((m) => m.replace(/_/g, " ")).join(", ") || "none"}</b></>
              ) : "Organization policies apply."}
            </div>
          </>
        )}
        {step === 2 && selected && (
          <dl className="grid grid-cols-[160px_1fr] gap-x-4 gap-y-3 text-sm">
            <dt className="text-muted-foreground">Repository</dt><dd className="font-medium">{selected.path_with_namespace}</dd>
            <dt className="text-muted-foreground">Default branch</dt><dd><code>{selected.default_branch ?? "—"}</code></dd>
            <dt className="text-muted-foreground">Your GitLab access</dt><dd>{selected.access_level_name}</dd>
            <dt className="text-muted-foreground">Favorite</dt><dd>{favorite ? "Yes" : "No"}</dd>
            <dt className="text-muted-foreground">Engineering tasks</dt><dd>{canWrite ? "Allowed" : "Read-only (Developer access required)"}</dd>
            {add.error && <dd className="col-span-2"><ErrorState error={add.error} /></dd>}
          </dl>
        )}
      </StepperDialogContent>
    </Dialog>
  );
}
