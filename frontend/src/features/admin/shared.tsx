import { useMutation, useQueryClient, type QueryKey } from "@tanstack/react-query";
import { CheckCircle2, XCircle } from "lucide-react";
import type { ReactNode } from "react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent } from "@/components/ui/dialog";
import { ErrorState } from "@/components/ui/feedback";
import { cn } from "@/lib/utils";

/** Mutation that refreshes the given queries on success. */
export function useSave<TVars, TResult = unknown>(fn: (v: TVars) => Promise<TResult>, invalidate: QueryKey[], onSuccess?: (r: TResult) => void) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: fn,
    onSuccess: (r) => {
      for (const k of invalidate) void qc.invalidateQueries({ queryKey: k });
      onSuccess?.(r);
    },
  });
}

export function ConnectionResult({ result }: { result: Record<string, unknown> | null | undefined }) {
  if (!result) return null;
  const ok = Boolean(result.ok);
  const checks = (result.checks as { check: string; ok: boolean; note?: string | null; error?: string; detail?: string; latency_ms?: number }[] | undefined) ?? [];
  return (
    <div className={cn("rounded-md border px-3 py-2 text-sm", ok ? "border-success/30 bg-success-soft" : "border-danger/30 bg-danger-soft")}>
      <div className="flex items-center gap-2 font-medium">
        {ok ? <CheckCircle2 className="size-4 text-success" /> : <XCircle className="size-4 text-danger" />}
        {ok ? "Connection successful" : "Connection failed"}
        {typeof result.latency_ms === "number" && <span className="text-xs font-normal text-muted-foreground">{result.latency_ms} ms</span>}
      </div>
      {checks.map((c) => (
        <div key={c.check} className="mt-1 flex items-center gap-2 text-xs">
          {c.ok ? <CheckCircle2 className="size-3 text-success" /> : <XCircle className="size-3 text-danger" />}
          <span className="font-mono">{c.check}</span>
          <span className="text-muted-foreground">{c.note ?? c.detail ?? c.error ?? ""}{c.latency_ms ? ` · ${c.latency_ms} ms` : ""}</span>
        </div>
      ))}
      {Array.isArray(result.models) && <div className="mt-1 text-xs text-muted-foreground">Models: {(result.models as string[]).slice(0, 8).join(", ") || "none reported"}</div>}
      {typeof result.models_error === "string" && <div className="mt-1 text-xs text-danger">{result.models_error}</div>}
    </div>
  );
}

export function SecretState({ set, label = "Secret" }: { set: boolean; label?: string }) {
  return <Badge tone={set ? "success" : "neutral"}>{label} {set ? "stored (encrypted)" : "not set"}</Badge>;
}

export function Section({ title, description, children, action }: { title: string; description?: string; children: ReactNode; action?: ReactNode }) {
  return (
    <section className="space-y-3">
      <div className="flex items-end justify-between gap-4">
        <div>
          <h2 className="text-base font-semibold">{title}</h2>
          {description && <p className="text-xs text-muted-foreground">{description}</p>}
        </div>
        {action}
      </div>
      {children}
    </section>
  );
}

export function JsonEditor({ value, onChange, rows = 18, invalid }: { value: string; onChange: (v: string) => void; rows?: number; invalid?: boolean }) {
  return (
    <textarea
      value={value} onChange={(e) => onChange(e.target.value)} rows={rows} spellCheck={false}
      className={cn("w-full rounded-md border bg-slate-950 p-3 font-mono text-xs leading-relaxed text-slate-100 focus:outline-none focus:ring-2", invalid ? "ring-2 ring-danger" : "focus:ring-primary/30")}
    />
  );
}

export function tryParse(text: string): { ok: true; value: unknown } | { ok: false; error: string } {
  try {
    return { ok: true, value: JSON.parse(text) };
  } catch (e) {
    return { ok: false, error: (e as Error).message };
  }
}

/** Small confirmation dialog for consequential admin actions (disable account, end sessions, delete role). */
export function ConfirmDialog({ open, onOpenChange, title, description, confirmLabel, tone = "danger", loading, error, onConfirm }: {
  open: boolean; onOpenChange: (o: boolean) => void; title: string; description: ReactNode; confirmLabel: string;
  tone?: "danger" | "primary"; loading?: boolean; error?: unknown; onConfirm: () => void;
}) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent title={title} footer={<>
        <Button onClick={() => onOpenChange(false)}>Cancel</Button>
        <Button variant={tone} loading={loading} onClick={onConfirm}>{confirmLabel}</Button>
      </>}>
        <div className="space-y-3 text-sm">
          {error ? <ErrorState error={error} /> : null}
          <div className="text-muted-foreground">{description}</div>
        </div>
      </DialogContent>
    </Dialog>
  );
}
