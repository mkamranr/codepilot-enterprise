import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Check, MessageSquareWarning, X } from "lucide-react";
import { useState } from "react";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent } from "@/components/ui/dialog";
import { ErrorState } from "@/components/ui/feedback";
import { Field, Textarea } from "@/components/ui/form";
import { usePermissions } from "@/hooks/useAuth";
import { post } from "@/lib/api";
import type { Approval, ImplementationPlan } from "@/lib/types";

type Action = "approve" | "reject" | "request-changes";

const REQUIRED_PERMISSION: Record<string, string> = {
  implementation_plan: "tasks.approve_plan",
  code_modification: "tasks.approve_changes",
  sensitive_command: "tasks.approve_changes",
  high_risk_change: "tasks.approve_changes",
  intervention: "tasks.approve_changes",
  merge_request: "tasks.approve_mr",
};

const ACTION_COPY: Record<Action, { title: string; button: string; requireComment: boolean }> = {
  approve: { title: "Approve", button: "Approve", requireComment: false },
  reject: { title: "Reject", button: "Reject", requireComment: false },
  "request-changes": { title: "Request changes", button: "Send feedback", requireComment: true },
};

export function useDecision(approval: Approval) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ action, comment, editedPlan }: { action: Action; comment?: string; editedPlan?: ImplementationPlan }) =>
      post<Approval>(`/approvals/${approval.id}/${action}`, { comment: comment || null, edited_plan: editedPlan ?? null }),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["task", approval.task_id] });
      void qc.invalidateQueries({ queryKey: ["approvals"] });
      void qc.invalidateQueries({ queryKey: ["dashboard"] });
    },
  });
}

/** Approve / Request changes / Reject with an optional (or required) comment. */
export function ApprovalActions({ approval, editedPlan, size = "md", compact }: {
  approval: Approval; editedPlan?: ImplementationPlan; size?: "sm" | "md"; compact?: boolean;
}) {
  const { has } = usePermissions();
  const decision = useDecision(approval);
  const [action, setAction] = useState<Action | null>(null);
  const [comment, setComment] = useState("");
  const allowed = has(REQUIRED_PERMISSION[approval.approval_type] ?? "tasks.approve_changes");
  if (approval.status !== "pending") return null;
  if (!allowed) return <span className="text-xs text-muted-foreground">You don't have permission to decide this approval.</span>;

  const canRequestChanges = approval.approval_type !== "code_modification" && approval.approval_type !== "sensitive_command";
  const copy = action ? ACTION_COPY[action] : null;
  const submit = () => {
    if (!action) return;
    decision.mutate({ action, comment, editedPlan: action === "approve" ? editedPlan : undefined }, {
      onSuccess: () => { setAction(null); setComment(""); },
    });
  };

  return (
    <>
      <div className="flex flex-wrap items-center gap-2">
        <Button variant="success" size={size} onClick={() => setAction("approve")}><Check /> {compact ? "Approve" : editedPlan ? "Approve edited plan" : "Approve"}</Button>
        {canRequestChanges && <Button size={size} onClick={() => setAction("request-changes")}><MessageSquareWarning /> Request changes</Button>}
        <Button variant="danger-outline" size={size} onClick={() => setAction("reject")}><X /> Reject</Button>
      </div>
      <Dialog open={action !== null} onOpenChange={(o) => !o && setAction(null)}>
        {copy && (
          <DialogContent
            title={`${copy.title}: ${approval.title}`}
            description="Your decision is recorded in the audit log and the workflow resumes immediately."
            footer={<>
              <Button onClick={() => setAction(null)}>Cancel</Button>
              <Button variant={action === "reject" ? "danger" : "primary"} loading={decision.isPending}
                disabled={copy.requireComment && !comment.trim()} onClick={submit}>{copy.button}</Button>
            </>}
          >
            <div className="space-y-3">
              {action === "approve" && editedPlan && (
                <div className="rounded-md bg-primary-soft px-3 py-2 text-xs text-primary">The plan you edited will replace the generated plan.</div>
              )}
              <Field label={copy.requireComment ? "What should change?" : "Comment (optional)"} required={copy.requireComment}>
                <Textarea autoFocus value={comment} onChange={(e) => setComment(e.target.value)} placeholder={
                  action === "request-changes" ? "Describe the changes the agents should make…" : "Add context for the audit trail…"} />
              </Field>
              {decision.error && <ErrorState error={decision.error} />}
            </div>
          </DialogContent>
        )}
      </Dialog>
    </>
  );
}
