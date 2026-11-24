// Users & Access: users (roles, status, lockout, sessions), the role editor and the sign-in & session policy.
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { Ban, CheckCircle2, KeyRound, Lock, LogOut, MonitorSmartphone, Plus, Save, Search, ShieldAlert, Trash2, Unlock, Users } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { Avatar } from "@/components/layout/AppShell";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardBody } from "@/components/ui/card";
import { Dialog, DialogContent } from "@/components/ui/dialog";
import { EmptyState, ErrorState, Skeleton } from "@/components/ui/feedback";
import { Field, Input, Select, Textarea } from "@/components/ui/form";
import { usePermissions } from "@/hooks/useAuth";
import { del, get, post, put } from "@/lib/api";
import type { Page as PageT } from "@/lib/types";
import { cn, formatDateTime, timeAgo } from "@/lib/utils";
import type { AccessPolicy, AdminRole, AdminUser, PermissionInfo, RolesResponse, SessionRow } from "./securityTypes";
import { ConfirmDialog, Section, useSave } from "./shared";

const PER_PAGE = 25;

function useRoles() {
  return useQuery({ queryKey: ["admin", "roles"], queryFn: () => get<RolesResponse>("/admin/roles") });
}

function StatusBadges({ u }: { u: AdminUser }) {
  return (
    <div className="flex flex-wrap gap-1">
      <Badge tone={u.is_active ? "success" : "neutral"}>{u.is_active ? "Active" : "Disabled"}</Badge>
      {u.locked_until && <Badge tone="danger"><Lock />Locked until {new Date(u.locked_until).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}</Badge>}
      {u.is_local && <Badge tone="outline"><KeyRound />Local account</Badge>}
    </div>
  );
}

type Pending = { kind: "disable" | "enable" | "role" | "sessions"; user: AdminUser; role?: string } | null;

export function UsersTab() {
  const { has, me } = usePermissions();
  const canManage = has("users.manage");
  const [search, setSearch] = useState("");
  const [role, setRole] = useState("");
  const [status, setStatus] = useState("");
  const [page, setPage] = useState(1);
  const [pending, setPending] = useState<Pending>(null);
  const [sessionsFor, setSessionsFor] = useState<AdminUser | null>(null);
  const users = useQuery({
    queryKey: ["admin", "users", search, role, status, page],
    queryFn: () => get<PageT<AdminUser>>("/admin/users", { search, role, status, page, per_page: PER_PAGE }),
    placeholderData: keepPreviousData,
  });
  const roles = useRoles();
  const refresh = [["admin", "users"], ["admin", "roles"], ["admin", "security"]];
  const update = useSave((v: { id: string; role?: string; is_active?: boolean }) => put(`/admin/users/${v.id}`, { role: v.role, is_active: v.is_active }), refresh, () => setPending(null));
  const endSessions = useSave((id: string) => del(`/admin/users/${id}/sessions`), refresh, () => setPending(null));
  const unlock = useSave((id: string) => post(`/admin/users/${id}/unlock`), refresh);
  const roleName = (n?: string) => roles.data?.roles.find((r) => r.name === n)?.display_name ?? n;

  const confirm = () => {
    if (!pending) return;
    if (pending.kind === "sessions") endSessions.mutate(pending.user.id);
    else if (pending.kind === "role") update.mutate({ id: pending.user.id, role: pending.role });
    else update.mutate({ id: pending.user.id, is_active: pending.kind === "enable" });
  };
  const total = users.data?.total ?? 0;
  return (
    <div className="space-y-4">
      {unlock.error && <ErrorState error={unlock.error} />}
      <Card>
        <div className="flex flex-wrap items-center gap-2 border-b px-4 py-3">
          <div className="relative w-72"><Search className="absolute left-2.5 top-2.5 size-4 text-muted-foreground" /><Input className="pl-8" aria-label="Search users" placeholder="Search name, username or email…" value={search} onChange={(e) => { setSearch(e.target.value); setPage(1); }} /></div>
          <Select aria-label="Filter by role" className="w-44" value={role} onChange={(e) => { setRole(e.target.value); setPage(1); }}>
            <option value="">All roles</option>
            {roles.data?.roles.map((r) => <option key={r.id} value={r.name}>{r.display_name}</option>)}
          </Select>
          <Select aria-label="Filter by status" className="w-40" value={status} onChange={(e) => { setStatus(e.target.value); setPage(1); }}>
            <option value="">Any status</option><option value="active">Active</option><option value="disabled">Disabled</option><option value="locked">Locked</option>
          </Select>
          <span className="ml-auto text-xs text-muted-foreground">{total} user{total === 1 ? "" : "s"}</span>
        </div>
        {users.error && <div className="p-4"><ErrorState error={users.error} /></div>}
        {users.isLoading ? <Skeleton className="m-4 h-40" /> : !users.data?.items.length ? <EmptyState icon={<Users />} title="No users match" /> : (
          <table className="w-full text-sm">
            <thead className="border-b text-left text-xs text-muted-foreground"><tr>{["User", "Role", "Status", "Sessions", "Last sign-in", ""].map((h, i) => <th key={i} className="px-4 py-2.5 font-medium">{h}</th>)}</tr></thead>
            <tbody className="divide-y">{users.data.items.map((u) => {
              const self = u.id === me?.id;
              return (
                <tr key={u.id} className={cn(!u.is_active && "bg-muted/30")}>
                  <td className="px-4 py-2.5"><div className="flex items-center gap-3"><Avatar name={u.full_name ?? u.username} url={u.avatar_url} /><div><div className="font-medium">{u.full_name ?? u.username}{self && <span className="ml-1.5 text-xs font-normal text-muted-foreground">(you)</span>}</div><div className="text-xs text-muted-foreground">@{u.username}{u.email ? ` · ${u.email}` : ""}</div></div></div></td>
                  <td className="px-4 py-2.5">
                    {canManage && !self ? (
                      <Select aria-label={`Role of ${u.username}`} value={u.role} onChange={(e) => setPending({ kind: "role", user: u, role: e.target.value })} className="h-8 w-44 text-xs">
                        {roles.data?.roles.map((r) => <option key={r.id} value={r.name}>{r.display_name}</option>)}
                      </Select>
                    ) : <Badge tone="primary">{u.role_display_name}</Badge>}
                  </td>
                  <td className="px-4 py-2.5"><StatusBadges u={u} /></td>
                  <td className="px-4 py-2.5">
                    <Button size="sm" variant="ghost" onClick={() => setSessionsFor(u)} aria-label={`Sessions of ${u.username}`}><MonitorSmartphone />{u.active_sessions}</Button>
                  </td>
                  <td className="px-4 py-2.5 text-xs text-muted-foreground" title={formatDateTime(u.last_login_at)}>{timeAgo(u.last_login_at)}</td>
                  <td className="px-4 py-2.5">
                    {canManage && !self && (
                      <div className="flex justify-end gap-1.5">
                        {u.locked_until && <Button size="sm" onClick={() => unlock.mutate(u.id)} loading={unlock.isPending}><Unlock />Unlock</Button>}
                        {u.active_sessions > 0 && <Button size="sm" variant="ghost" onClick={() => setPending({ kind: "sessions", user: u })}><LogOut />End sessions</Button>}
                        <Button size="sm" variant={u.is_active ? "danger-outline" : "success"} onClick={() => setPending({ kind: u.is_active ? "disable" : "enable", user: u })}>
                          {u.is_active ? <><Ban />Disable</> : <><CheckCircle2 />Enable</>}
                        </Button>
                      </div>
                    )}
                  </td>
                </tr>
              );
            })}</tbody>
          </table>
        )}
        {total > PER_PAGE && (
          <div className="flex items-center justify-end gap-2 border-t px-4 py-3 text-xs text-muted-foreground">
            Page {page} of {Math.ceil(total / PER_PAGE)}
            <Button size="sm" disabled={page <= 1} onClick={() => setPage(page - 1)}>Previous</Button>
            <Button size="sm" disabled={!users.data?.next_page} onClick={() => setPage(page + 1)}>Next</Button>
          </div>
        )}
      </Card>
      <p className="text-xs text-muted-foreground">You can only grant roles whose permissions you hold yourself, and only a Super Admin can change a Super Admin. GitLab permissions still apply to every repository action.</p>

      <ConfirmDialog
        open={pending !== null} onOpenChange={(o) => { if (!o) { setPending(null); update.reset(); endSessions.reset(); } }}
        title={pending?.kind === "role" ? "Change role" : pending?.kind === "sessions" ? "End all sessions" : pending?.kind === "enable" ? "Enable account" : "Disable account"}
        confirmLabel={pending?.kind === "role" ? "Change role" : pending?.kind === "sessions" ? "End sessions" : pending?.kind === "enable" ? "Enable" : "Disable"}
        tone={pending?.kind === "enable" || pending?.kind === "role" ? "primary" : "danger"}
        loading={update.isPending || endSessions.isPending} error={update.error ?? endSessions.error} onConfirm={confirm}
        description={pending && (pending.kind === "role"
          ? <>Change <b>@{pending.user.username}</b> from <b>{pending.user.role_display_name}</b> to <b>{roleName(pending.role)}</b>? It takes effect on their next request.</>
          : pending.kind === "sessions" ? <>Sign <b>@{pending.user.username}</b> out everywhere ({pending.user.active_sessions} session{pending.user.active_sessions === 1 ? "" : "s"}).</>
          : pending.kind === "enable" ? <>Allow <b>@{pending.user.username}</b> to sign in again.</>
          : <>Disable <b>@{pending.user.username}</b>? They are signed out immediately and cannot sign in until re-enabled. Their tasks and history are kept.</>)}
      />
      <UserSessionsDialog user={sessionsFor} onClose={() => setSessionsFor(null)} canManage={canManage && sessionsFor?.id !== me?.id} />
    </div>
  );
}

export function SessionList({ sessions, onRevoke, revoking }: { sessions: SessionRow[]; onRevoke?: (s: SessionRow) => void; revoking?: boolean }) {
  if (!sessions.length) return <EmptyState icon={<MonitorSmartphone />} title="No active sessions" />;
  return (
    <ul className="divide-y rounded-md border">
      {sessions.map((s) => (
        <li key={s.id} className="flex items-center gap-3 px-3 py-2.5 text-sm">
          <MonitorSmartphone className="size-4 shrink-0 text-muted-foreground" />
          <div className="min-w-0 flex-1">
            <div className="truncate font-medium" title={s.user_agent ?? ""}>{browserLabel(s.user_agent)}{s.current && <Badge tone="success" className="ml-2">This session</Badge>}</div>
            <div className="text-xs text-muted-foreground">{s.ip_address ?? "unknown address"}{s.method ? ` · ${s.method === "local" ? "password" : "GitLab"}` : ""} · signed in {timeAgo(s.created_at)} · active {timeAgo(s.last_seen_at)} · expires {formatDateTime(s.expires_at)}</div>
          </div>
          {onRevoke && !s.current && <Button size="sm" variant="ghost" loading={revoking} onClick={() => onRevoke(s)} aria-label="End session"><LogOut />End</Button>}
        </li>
      ))}
    </ul>
  );
}

function browserLabel(ua: string | null): string {
  if (!ua) return "Unknown device";
  const browser = /Edg\//.test(ua) ? "Edge" : /Firefox\//.test(ua) ? "Firefox" : /Chrome\//.test(ua) ? "Chrome" : /Safari\//.test(ua) ? "Safari" : (ua.split(/[ /]/)[0] ?? "Browser");
  const os = /Windows/.test(ua) ? "Windows" : /Mac OS X/.test(ua) ? "macOS" : /Linux/.test(ua) ? "Linux" : /Android/.test(ua) ? "Android" : /iPhone|iPad/.test(ua) ? "iOS" : "";
  return os ? `${browser} on ${os}` : browser;
}

function UserSessionsDialog({ user, onClose, canManage }: { user: AdminUser | null; onClose: () => void; canManage: boolean }) {
  const q = useQuery({ queryKey: ["admin", "users", user?.id, "sessions"], queryFn: () => get<SessionRow[]>(`/admin/users/${user!.id}/sessions`), enabled: !!user });
  const keys = [["admin", "users"], ["admin", "security"]];
  const revoke = useSave((s: SessionRow) => del(`/admin/users/${user!.id}/sessions/${s.id}`), keys);
  const revokeAll = useSave(() => del(`/admin/users/${user!.id}/sessions`), keys);
  return (
    <Dialog open={!!user} onOpenChange={(o) => { if (!o) onClose(); }}>
      <DialogContent className="max-w-2xl" title={`Sessions — @${user?.username ?? ""}`} description="Signed-in browsers. Ending a session signs that browser out on its next request."
        footer={canManage && (q.data?.length ?? 0) > 0 ? <Button variant="danger-outline" loading={revokeAll.isPending} onClick={() => revokeAll.mutate(undefined)}><LogOut />End all sessions</Button> : undefined}>
        {(revoke.error || revokeAll.error) && <div className="mb-3"><ErrorState error={revoke.error ?? revokeAll.error} /></div>}
        {q.isLoading ? <Skeleton className="h-24" /> : q.error ? <ErrorState error={q.error} /> : <SessionList sessions={q.data ?? []} onRevoke={canManage ? (s) => revoke.mutate(s) : undefined} revoking={revoke.isPending} />}
      </DialogContent>
    </Dialog>
  );
}

// ------------------------------------------------------------------ roles
function groupCatalogue(catalogue: PermissionInfo[]) {
  const groups = new Map<string, PermissionInfo[]>();
  for (const p of catalogue) groups.set(p.group, [...(groups.get(p.group) ?? []), p]);
  return [...groups.entries()];
}

export function RolesTab() {
  const { has, me } = usePermissions();
  const canManage = has("users.manage");
  const { data, isLoading, error } = useRoles();
  const [selected, setSelected] = useState<string | null>(null);
  const [creating, setCreating] = useState(false);
  const role = data?.roles.find((r) => r.id === selected) ?? data?.roles[0];
  if (isLoading) return <Skeleton className="h-96" />;
  if (error || !data) return <ErrorState error={error} />;
  return (
    <div className="grid gap-5 lg:grid-cols-[280px_1fr]">
      <Card className="h-fit">
        <div className="flex items-center justify-between border-b px-4 py-3">
          <span className="text-sm font-semibold">Roles</span>
          {canManage && <Button size="sm" variant="primary" onClick={() => setCreating(true)}><Plus />New role</Button>}
        </div>
        <ul className="p-1.5">{data.roles.map((r) => (
          <li key={r.id}>
            <button type="button" onClick={() => setSelected(r.id)} className={cn("flex w-full items-center gap-2 rounded-md px-3 py-2 text-left text-sm hover:bg-muted", role?.id === r.id && "bg-primary-soft text-primary")}>
              <span className="flex-1 font-medium">{r.display_name}</span>
              {!r.is_system && <Badge tone="info">Custom</Badge>}
              <span className="text-xs text-muted-foreground" title="Users with this role">{r.user_count}</span>
            </button>
          </li>
        ))}</ul>
      </Card>
      {role && <RoleEditor key={role.id} role={role} catalogue={data.catalogue} canManage={canManage} isOwnRole={me?.role === role.name} onDeleted={() => setSelected(null)} />}
      <CreateRoleDialog open={creating} onOpenChange={setCreating} catalogue={data.catalogue} grantable={new Set(me?.permissions ?? [])} superAdmin={me?.role === "super_admin"} onCreated={(r) => setSelected(r.id)} />
    </div>
  );
}

function PermissionGrid({ catalogue, value, onChange, disabled, grantable }: {
  catalogue: PermissionInfo[]; value: Set<string>; onChange: (v: Set<string>) => void; disabled: boolean; grantable: (p: string) => boolean;
}) {
  const toggle = (p: string) => { const n = new Set(value); if (n.has(p)) n.delete(p); else n.add(p); onChange(n); };
  return (
    <div className="space-y-5">
      {groupCatalogue(catalogue).map(([group, perms]) => (
        <fieldset key={group}>
          <legend className="mb-2 text-xs font-semibold uppercase tracking-wide text-muted-foreground">{group}</legend>
          <div className="grid gap-2 sm:grid-cols-2">{perms.map((p) => {
            const locked = disabled || !grantable(p.name);
            return (
              <label key={p.name} className={cn("flex items-start gap-2.5 rounded-md border px-3 py-2", value.has(p.name) && "border-primary/40 bg-primary-soft/40", locked ? "cursor-not-allowed opacity-70" : "cursor-pointer hover:bg-muted/50")}
                title={!disabled && !grantable(p.name) ? "You cannot grant a permission you do not hold." : undefined}>
                <input type="checkbox" className="mt-0.5" checked={value.has(p.name)} disabled={locked} onChange={() => toggle(p.name)} aria-label={p.label} />
                <span className="min-w-0">
                  <span className="flex items-center gap-1.5 text-sm font-medium">{p.label}{p.sensitive && <Badge tone="warning"><ShieldAlert />Sensitive</Badge>}</span>
                  <span className="block text-xs text-muted-foreground">{p.description}</span>
                  <span className="block font-mono text-[10px] text-muted-foreground/80">{p.name}</span>
                </span>
              </label>
            );
          })}</div>
        </fieldset>
      ))}
    </div>
  );
}

function RoleEditor({ role, catalogue, canManage, isOwnRole, onDeleted }: { role: AdminRole; catalogue: PermissionInfo[]; canManage: boolean; isOwnRole: boolean; onDeleted: () => void }) {
  const { me } = usePermissions();
  const [perms, setPerms] = useState(new Set(role.permissions));
  const [displayName, setDisplayName] = useState(role.display_name);
  const [description, setDescription] = useState(role.description ?? "");
  const [confirmDelete, setConfirmDelete] = useState(false);
  useEffect(() => { setPerms(new Set(role.permissions)); setDisplayName(role.display_name); setDescription(role.description ?? ""); }, [role]);
  const editable = canManage && role.editable;
  const mine = useMemo(() => new Set(me?.permissions ?? []), [me]);
  const grantable = (p: string) => me?.role === "super_admin" || mine.has(p) || perms.has(p);
  const save = useSave(() => put(`/admin/roles/${role.id}`, { display_name: displayName, description, permissions: [...perms].sort() }), [["admin", "roles"], ["auth", "me"]]);
  const remove = useSave(() => del(`/admin/roles/${role.id}`), [["admin", "roles"]], () => { setConfirmDelete(false); onDeleted(); });
  const dirty = displayName !== role.display_name || description !== (role.description ?? "") || [...perms].sort().join() !== [...role.permissions].sort().join();
  const added = [...perms].filter((p) => !role.permissions.includes(p));
  const removed = role.permissions.filter((p) => !perms.has(p));
  return (
    <Card>
      <CardBody className="space-y-5 pt-5">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <div className="flex items-center gap-2"><h2 className="text-lg font-semibold">{role.display_name}</h2><Badge tone={role.is_system ? "neutral" : "info"}>{role.is_system ? "Built-in" : "Custom"}</Badge></div>
            <div className="font-mono text-xs text-muted-foreground">{role.name} · {role.user_count} user{role.user_count === 1 ? "" : "s"} · {role.permissions.length} permissions</div>
          </div>
          {editable && (
            <div className="flex gap-2">
              {role.deletable && <Button variant="danger-outline" disabled={role.user_count > 0} title={role.user_count > 0 ? "Assign its users another role first." : undefined} onClick={() => setConfirmDelete(true)}><Trash2 />Delete</Button>}
              <Button variant="primary" disabled={!dirty} loading={save.isPending} onClick={() => save.mutate(undefined)}><Save />Save role</Button>
            </div>
          )}
        </div>
        {!role.editable && <div className="flex items-center gap-2 rounded-md border border-info/30 bg-info-soft px-3 py-2 text-xs text-info"><Lock className="size-3.5" />{isOwnRole ? "This is your own role — another administrator must change it." : role.read_only_reason ?? "Read only."}</div>}
        {save.error && <ErrorState error={save.error} />}
        {editable && (
          <div className="grid gap-3 sm:grid-cols-2">
            <Field label="Display name"><Input value={displayName} onChange={(e) => setDisplayName(e.target.value)} /></Field>
            <Field label="Description"><Input value={description} onChange={(e) => setDescription(e.target.value)} placeholder="What is this role for?" /></Field>
          </div>
        )}
        {dirty && (added.length > 0 || removed.length > 0) && (
          <div className="rounded-md border bg-muted/40 px-3 py-2 text-xs">
            {added.length > 0 && <div className="text-success">+ {added.join(", ")}</div>}
            {removed.length > 0 && <div className="text-danger">− {removed.join(", ")}</div>}
            <div className="mt-1 text-muted-foreground">Applies to {role.user_count} user{role.user_count === 1 ? "" : "s"} on their next request.</div>
          </div>
        )}
        <PermissionGrid catalogue={catalogue} value={perms} onChange={setPerms} disabled={!editable} grantable={grantable} />
      </CardBody>
      <ConfirmDialog open={confirmDelete} onOpenChange={setConfirmDelete} title="Delete role" confirmLabel="Delete role" loading={remove.isPending} error={remove.error}
        onConfirm={() => remove.mutate(undefined)} description={<>Delete <b>{role.display_name}</b>? Roles still assigned to users cannot be deleted.</>} />
    </Card>
  );
}

function CreateRoleDialog({ open, onOpenChange, catalogue, grantable, superAdmin, onCreated }: {
  open: boolean; onOpenChange: (o: boolean) => void; catalogue: PermissionInfo[]; grantable: Set<string>; superAdmin: boolean; onCreated: (r: AdminRole) => void;
}) {
  const [name, setName] = useState("");
  const [displayName, setDisplayName] = useState("");
  const [description, setDescription] = useState("");
  const [perms, setPerms] = useState<Set<string>>(new Set(["projects.view", "tasks.view"]));
  const create = useSave((roleKey: string) => post<AdminRole>("/admin/roles", { name: roleKey, display_name: displayName, description: description || null, permissions: [...perms] }), [["admin", "roles"]],
    (r) => { onCreated(r); onOpenChange(false); setName(""); setDisplayName(""); setDescription(""); });
  const key = name || displayName.toLowerCase().replace(/[^a-z0-9]+/g, "_").replace(/^_+|_+$/g, "");
  return (
    <Dialog open={open} onOpenChange={(o) => { if (!o) create.reset(); onOpenChange(o); }}>
      <DialogContent className="max-w-3xl" title="New role" description="Custom roles combine individual permissions. You can only include permissions you hold yourself."
        footer={<><Button onClick={() => onOpenChange(false)}>Cancel</Button><Button variant="primary" disabled={!displayName.trim()} loading={create.isPending} onClick={() => create.mutate(name || key)}>Create role</Button></>}>
        <div className="space-y-4">
          {create.error && <ErrorState error={create.error} />}
          <div className="grid gap-3 sm:grid-cols-2">
            <Field label="Display name" required><Input value={displayName} onChange={(e) => setDisplayName(e.target.value)} placeholder="Release manager" /></Field>
            <Field label="Key" hint="Lowercase letters, digits and underscores."><Input value={name} onChange={(e) => setName(e.target.value)} placeholder={key || "release_manager"} className="font-mono text-xs" /></Field>
            <Field label="Description" className="sm:col-span-2"><Textarea rows={2} value={description} onChange={(e) => setDescription(e.target.value)} /></Field>
          </div>
          <PermissionGrid catalogue={catalogue} value={perms} onChange={setPerms} disabled={false} grantable={(p) => superAdmin || grantable.has(p)} />
        </div>
      </DialogContent>
    </Dialog>
  );
}

// ------------------------------------------------------------------ sign-in & session policy
export function AccessPolicyCard({ canManage }: { canManage: boolean }) {
  const { data, isLoading, error } = useQuery({ queryKey: ["admin", "access-policy"], queryFn: () => get<{ settings: AccessPolicy; defaults: AccessPolicy }>("/admin/access-policy") });
  const [form, setForm] = useState<AccessPolicy | null>(null);
  useEffect(() => { if (data) setForm(data.settings); }, [data]);
  const save = useSave(() => put("/admin/access-policy", form), [["admin", "access-policy"], ["admin", "general"]]);
  if (isLoading || !form) return error ? <ErrorState error={error} /> : <Skeleton className="h-60" />;
  const num = (k: keyof AccessPolicy) => ({ type: "number", disabled: !canManage, value: form[k], onChange: (e: React.ChangeEvent<HTMLInputElement>) => setForm({ ...form, [k]: Number(e.target.value) }) });
  return (
    <Section title="Sign-in & sessions" description="Enforced by the backend on every request. Shorter limits also apply to sessions that are already open."
      action={canManage ? <Button variant="primary" loading={save.isPending} onClick={() => save.mutate(undefined)}><Save />Save</Button> : undefined}>
      {save.error && <ErrorState error={save.error} />}
      <Card>
        <CardBody className="grid gap-4 pt-5 sm:grid-cols-2 lg:grid-cols-3">
          <Field label="Session lifetime (hours)" hint="Absolute; users sign in again afterwards. Same value as General → Session timeout."><Input {...num("session_lifetime_hours")} min={1} max={720} /></Field>
          <Field label="Idle timeout (minutes)" hint="Sign out after inactivity. 0 = off."><Input {...num("idle_timeout_minutes")} min={0} /></Field>
          <Field label="Max sessions per user" hint="Oldest sessions end when exceeded. 0 = unlimited."><Input {...num("max_sessions_per_user")} min={0} max={100} /></Field>
          <Field label="Lock after failed sign-ins" hint="Password sign-in (local accounts). 0 = never lock."><Input {...num("lockout_threshold")} min={0} max={100} /></Field>
          <Field label="Lockout duration (minutes)" hint="Administrators can unlock accounts in Users & Access."><Input {...num("lockout_minutes")} min={1} /></Field>
        </CardBody>
      </Card>
    </Section>
  );
}
