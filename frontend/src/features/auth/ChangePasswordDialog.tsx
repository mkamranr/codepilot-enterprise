import { useMutation } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent } from "@/components/ui/dialog";
import { ErrorState } from "@/components/ui/feedback";
import { Field, Input } from "@/components/ui/form";
import { post } from "@/lib/api";

/** Password change for the local administrator account (GitLab users have no password here). */
export function ChangePasswordDialog({ open, onOpenChange }: { open: boolean; onOpenChange: (o: boolean) => void }) {
  const [current, setCurrent] = useState("");
  const [next, setNext] = useState("");
  const [repeat, setRepeat] = useState("");
  const reset = () => { setCurrent(""); setNext(""); setRepeat(""); };
  const change = useMutation({
    mutationFn: () => post("/auth/password", { current_password: current, new_password: next }),
    onSuccess: () => { reset(); onOpenChange(false); },
  });
  const mismatch = repeat.length > 0 && next !== repeat;
  const submit = (e: FormEvent) => { e.preventDefault(); if (!mismatch) change.mutate(); };
  return (
    <Dialog open={open} onOpenChange={(o) => { if (!o) { reset(); change.reset(); } onOpenChange(o); }}>
      <DialogContent title="Change password" description="Other sessions of this account are signed out.">
        <form id="change-password" onSubmit={submit} className="space-y-3 p-5">
          {change.error && <ErrorState error={change.error} />}
          <Field label="Current password"><Input type="password" autoComplete="current-password" value={current} onChange={(e) => setCurrent(e.target.value)} required /></Field>
          <Field label="New password" hint="At least 12 characters."><Input type="password" autoComplete="new-password" value={next} onChange={(e) => setNext(e.target.value)} required minLength={12} /></Field>
          <Field label="Repeat new password" error={mismatch ? "Passwords do not match." : undefined}><Input type="password" autoComplete="new-password" value={repeat} onChange={(e) => setRepeat(e.target.value)} required /></Field>
          <div className="flex justify-end gap-2 pt-2">
            <Button type="button" onClick={() => onOpenChange(false)}>Cancel</Button>
            <Button type="submit" variant="primary" loading={change.isPending} disabled={!current || next.length < 12 || next !== repeat}>Change password</Button>
          </div>
        </form>
      </DialogContent>
    </Dialog>
  );
}
