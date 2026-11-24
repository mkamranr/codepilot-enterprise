import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { LogOut } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent } from "@/components/ui/dialog";
import { ErrorState, Skeleton } from "@/components/ui/feedback";
import { SessionList } from "@/features/admin/AccessPages";
import type { SessionRow } from "@/features/admin/securityTypes";
import { del, get, post } from "@/lib/api";

/** The signed-in user's own browser sessions: see where they are signed in and end the others. */
export function SessionsDialog({ open, onOpenChange }: { open: boolean; onOpenChange: (o: boolean) => void }) {
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["auth", "sessions"], queryFn: () => get<SessionRow[]>("/auth/sessions"), enabled: open });
  const refresh = () => void qc.invalidateQueries({ queryKey: ["auth", "sessions"] });
  const revoke = useMutation({ mutationFn: (s: SessionRow) => del(`/auth/sessions/${s.id}`), onSuccess: refresh });
  const others = useMutation({ mutationFn: () => post<{ revoked: number }>("/auth/sessions/revoke-others"), onSuccess: refresh });
  const count = q.data?.filter((s) => !s.current).length ?? 0;
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-2xl" title="Active sessions" description="Browsers signed in to your account. End any you do not recognise."
        footer={count > 0 ? <Button variant="danger-outline" loading={others.isPending} onClick={() => others.mutate()}><LogOut />Sign out other sessions ({count})</Button> : undefined}>
        {(revoke.error || others.error) && <div className="mb-3"><ErrorState error={revoke.error ?? others.error} /></div>}
        {q.isLoading ? <Skeleton className="h-24" /> : q.error ? <ErrorState error={q.error} /> : <SessionList sessions={q.data ?? []} onRevoke={(s) => revoke.mutate(s)} revoking={revoke.isPending} />}
      </DialogContent>
    </Dialog>
  );
}
