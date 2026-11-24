import { useQuery } from "@tanstack/react-query";
import {
  Activity, Bell, CheckCircle2, ChevronDown, ChevronLeft, ChevronRight, ClipboardList, FileBarChart, FolderOpen, Home,
  LogOut, Plug, ScrollText, Search, Settings, SlidersHorizontal, Users, UsersRound,
  KeyRound,
  MonitorSmartphone,
} from "lucide-react";
import { useEffect, useRef, useState, type ReactNode } from "react";
import { Link, NavLink, Outlet, useLocation, useNavigate } from "react-router-dom";
import * as DropdownMenu from "@radix-ui/react-dropdown-menu";
import { ChangePasswordDialog } from "@/features/auth/ChangePasswordDialog";
import { SessionsDialog } from "@/features/auth/SessionsDialog";
import { useLogout, usePermissions } from "@/hooks/useAuth";
import { get } from "@/lib/api";
import type { DashboardSummary } from "@/lib/types";
import { cn } from "@/lib/utils";
import { useUiStore } from "@/lib/store";

export function Logo({ compact = false }: { compact?: boolean }) {
  return (
    <div className="flex items-center gap-2.5">
      <svg viewBox="0 0 32 32" className="size-9 shrink-0" aria-hidden>
        <defs>
          <linearGradient id="cp-a" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stopColor="#6d5dfc" /><stop offset="1" stopColor="#4f46e5" /></linearGradient>
          <linearGradient id="cp-b" x1="1" y1="0" x2="0" y2="1"><stop offset="0" stopColor="#f472b6" /><stop offset="1" stopColor="#fb923c" /></linearGradient>
        </defs>
        <path d="M8 6.5l17.5 19" stroke="url(#cp-a)" strokeWidth="6" strokeLinecap="round" />
        <path d="M25.5 6.5L8 25.5" stroke="url(#cp-b)" strokeWidth="6" strokeLinecap="round" opacity="0.95" />
      </svg>
      {!compact && (
        <div className="leading-[1.15]">
          <div className="text-[16px] font-bold tracking-tight">CodePilot</div>
          <div className="text-[13px] font-semibold text-slate-700">Enterprise</div>
        </div>
      )}
    </div>
  );
}

const navClass = (active: boolean, collapsed: boolean) => cn(
  "flex items-center gap-3 rounded-lg px-3 py-2.5 text-sm font-medium transition-colors [&_svg]:size-[18px] [&_svg]:shrink-0",
  active ? "bg-primary-soft text-primary" : "text-slate-600 hover:bg-muted hover:text-foreground",
  collapsed && "justify-center px-2",
);

function NavItem({ to, icon, label, collapsed, badge }: { to: string; icon: ReactNode; label: string; collapsed: boolean; badge?: number }) {
  return (
    <NavLink to={to} title={collapsed ? label : undefined} className={({ isActive }) => navClass(isActive, collapsed)}>
      {icon}
      {!collapsed && <span className="flex-1">{label}</span>}
      {!collapsed && badge ? <span className="rounded-full bg-warning px-1.5 text-[11px] font-semibold text-white">{badge}</span> : null}
    </NavLink>
  );
}

function AdminGroup({ collapsed }: { collapsed: boolean }) {
  const { has } = usePermissions();
  const { pathname } = useLocation();
  const inAdmin = pathname.startsWith("/admin");
  const [open, setOpen] = useState(inAdmin);
  useEffect(() => { if (inAdmin) setOpen(true); }, [inAdmin]);
  const items: { to: string; icon: ReactNode; label: string }[] = [];
  if (has("settings.view")) items.push({ to: "/admin/configuration", icon: <SlidersHorizontal />, label: "Configuration" }, { to: "/admin/integrations", icon: <Plug />, label: "Integrations" });
  if (has("users.view")) items.push({ to: "/admin/users", icon: <Users />, label: "Users & Access" });
  if (has("audit.view")) items.push({ to: "/admin/audit", icon: <ScrollText />, label: "Audit Logs" });
  if (!items.length) return null;
  if (collapsed) return <NavItem to={items[0]!.to} icon={<Settings />} label="Admin Settings" collapsed />;
  return (
    <div>
      <button onClick={() => setOpen((o) => !o)} className={cn(navClass(false, false), "w-full", inAdmin && "text-foreground")} aria-expanded={open}>
        <Settings /><span className="flex-1 text-left">Admin Settings</span>
        <ChevronDown className={cn("!size-4 text-muted-foreground transition-transform", open && "rotate-180")} />
      </button>
      {open && (
        <div className="mt-0.5 space-y-0.5 pl-4">
          {items.map((i) => (
            <NavLink key={i.to} to={i.to} className={({ isActive }) => cn(
              "flex items-center gap-2.5 rounded-md px-3 py-1.5 text-[13px] transition-colors [&_svg]:size-3.5",
              isActive ? "bg-primary-soft font-medium text-primary" : "text-slate-600 hover:bg-muted hover:text-foreground")}>
              {i.icon}{i.label}
            </NavLink>
          ))}
        </div>
      )}
    </div>
  );
}

function Sidebar() {
  const { me } = usePermissions();
  const collapsed = useUiStore((s) => s.sidebarCollapsed);
  const toggle = useUiStore((s) => s.toggleSidebar);
  const logout = useLogout();
  const [pwOpen, setPwOpen] = useState(false);
  const [sessionsOpen, setSessionsOpen] = useState(false);
  const { data } = useQuery({ queryKey: ["dashboard", "7d"], queryFn: () => get<DashboardSummary>("/dashboard/summary", { period: "7d" }), refetchInterval: 30_000 });
  const pending = data?.metrics.awaiting_approval ?? 0;
  return (
    <aside className={cn("flex h-full shrink-0 flex-col border-r bg-card transition-[width]", collapsed ? "w-[72px]" : "w-64")}>
      <div className={cn("flex h-[72px] items-center px-6", collapsed && "justify-center px-0")}>
        <Link to="/dashboard" aria-label="CodePilot Enterprise home"><Logo compact={collapsed} /></Link>
      </div>
      <nav className="flex-1 space-y-1 overflow-y-auto px-4 py-3" aria-label="Main">
        <NavItem to="/dashboard" icon={<Home />} label="Dashboard" collapsed={collapsed} />
        <NavItem to="/agents" icon={<UsersRound />} label="Agents" collapsed={collapsed} />
        <NavItem to="/projects" icon={<FolderOpen />} label="Projects" collapsed={collapsed} />
        <NavItem to="/tasks" icon={<ClipboardList />} label="Tasks" collapsed={collapsed} />
        <NavItem to="/approvals" icon={<CheckCircle2 />} label="Approvals" collapsed={collapsed} badge={pending} />
        <NavItem to="/activity" icon={<Activity />} label="Activity" collapsed={collapsed} />
        <NavItem to="/reports" icon={<FileBarChart />} label="Reports" collapsed={collapsed} />
        <AdminGroup collapsed={collapsed} />
      </nav>
      <div className="p-3">
        <DropdownMenu.Root>
          <DropdownMenu.Trigger className={cn("flex w-full items-center gap-3 rounded-lg p-2 text-left hover:bg-muted", collapsed && "justify-center")}>
            <Avatar name={me?.full_name ?? me?.username ?? "?"} url={me?.avatar_url} size={36} />
            {!collapsed && (
              <div className="min-w-0 flex-1">
                <div className="truncate text-sm font-semibold">{me?.full_name ?? me?.username}</div>
                <div className="truncate text-xs text-muted-foreground">{me?.email ?? `@${me?.username ?? ""}`}</div>
              </div>
            )}
            {!collapsed && <ChevronRight className="size-4 text-muted-foreground" />}
          </DropdownMenu.Trigger>
          <DropdownMenu.Portal>
            <DropdownMenu.Content side="right" align="end" sideOffset={8} className="z-50 min-w-52 rounded-lg border bg-card p-1 shadow-lg">
              <div className="px-2 py-1.5 text-xs text-muted-foreground">{me?.auth_method === "local" ? "Local administrator" : "Signed in via GitLab as"} <b>@{me?.username}</b> · {me?.role_display_name}</div>
              <DropdownMenu.Item onSelect={() => setSessionsOpen(true)} className="flex cursor-pointer items-center gap-2 rounded px-2 py-1.5 text-sm outline-none hover:bg-muted">
                <MonitorSmartphone className="size-4" /> Active sessions
              </DropdownMenu.Item>
              {me?.has_password && (
                <DropdownMenu.Item onSelect={() => setPwOpen(true)} className="flex cursor-pointer items-center gap-2 rounded px-2 py-1.5 text-sm outline-none hover:bg-muted">
                  <KeyRound className="size-4" /> Change password
                </DropdownMenu.Item>
              )}
              <DropdownMenu.Item onSelect={toggle} className="flex cursor-pointer items-center gap-2 rounded px-2 py-1.5 text-sm outline-none hover:bg-muted">
                {collapsed ? <ChevronRight className="size-4" /> : <ChevronLeft className="size-4" />} {collapsed ? "Expand sidebar" : "Collapse sidebar"}
              </DropdownMenu.Item>
              <DropdownMenu.Item onSelect={logout} className="flex cursor-pointer items-center gap-2 rounded px-2 py-1.5 text-sm outline-none hover:bg-muted">
                <LogOut className="size-4" /> Sign out
              </DropdownMenu.Item>
            </DropdownMenu.Content>
          </DropdownMenu.Portal>
        </DropdownMenu.Root>
        <ChangePasswordDialog open={pwOpen} onOpenChange={setPwOpen} />
        <SessionsDialog open={sessionsOpen} onOpenChange={setSessionsOpen} />
      </div>
    </aside>
  );
}

export function Avatar({ name, url, size = 32 }: { name: string; url?: string | null; size?: number }) {
  const initials = name.split(/[\s._-]+/).map((p) => p[0]).join("").slice(0, 2).toUpperCase();
  const [broken, setBroken] = useState(false);
  if (url && !broken) {
    return <img src={url} alt="" onError={() => setBroken(true)} className="shrink-0 rounded-full object-cover" style={{ width: size, height: size }} />;
  }
  return (
    <div className="flex shrink-0 items-center justify-center rounded-full bg-primary-soft text-xs font-semibold text-primary" style={{ width: size, height: size }}>
      {initials}
    </div>
  );
}

function Topbar() {
  const { me } = usePermissions();
  const navigate = useNavigate();
  const [q, setQ] = useState("");
  const inputRef = useRef<HTMLInputElement>(null);
  const { data: notes } = useQuery({
    queryKey: ["notifications"],
    queryFn: () => get<{ unread: number; items: { id: string; title: string; body: string | null; link: string | null; read: boolean; created_at: string }[] }>("/notifications"),
    refetchInterval: 30_000,
  });
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        inputRef.current?.focus();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);
  return (
    <header className="flex h-[72px] shrink-0 items-center gap-4 border-b bg-card px-8">
      <DropdownMenu.Root>
        <DropdownMenu.Trigger className="flex items-center gap-2 rounded-lg border px-3 py-2 text-sm font-semibold hover:bg-muted">
          {me?.organization_name ?? "Organization"} <ChevronDown className="size-4 text-muted-foreground" />
        </DropdownMenu.Trigger>
        <DropdownMenu.Portal>
          <DropdownMenu.Content align="start" sideOffset={6} className="z-50 min-w-64 rounded-lg border bg-card p-1 shadow-lg">
            <div className="px-3 py-2 text-xs text-muted-foreground">Organization</div>
            <div className="flex items-center justify-between rounded px-3 py-2 text-sm font-medium">{me?.organization_name}<CheckCircle2 className="size-4 text-primary" /></div>
            {me?.gitlab_accounts.map((a) => (
              <div key={a.instance_id} className="border-t px-3 py-2 text-xs text-muted-foreground">GitLab: <b className="text-foreground">{a.instance_name}</b> as @{a.gitlab_username}</div>
            ))}
          </DropdownMenu.Content>
        </DropdownMenu.Portal>
      </DropdownMenu.Root>
      <form
        className="mx-auto flex w-full max-w-md items-center gap-2 rounded-lg border bg-background px-3 py-2"
        onSubmit={(e) => { e.preventDefault(); navigate(`/projects?search=${encodeURIComponent(q)}`); }}
        role="search"
      >
        <Search className="size-4 text-muted-foreground" />
        <input ref={inputRef} value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search..." className="w-full bg-transparent text-sm outline-none placeholder:text-muted-foreground" aria-label="Search projects" />
        <kbd className="whitespace-nowrap font-sans text-xs text-muted-foreground">Ctrl + K</kbd>
      </form>
      <DropdownMenu.Root>
        <DropdownMenu.Trigger className="relative rounded-md p-2 text-slate-700 hover:bg-muted" aria-label="Notifications">
          <Bell className="size-5" />
          {notes?.unread ? <span className="absolute right-1.5 top-1.5 size-2 rounded-full bg-danger" /> : null}
        </DropdownMenu.Trigger>
        <DropdownMenu.Portal>
          <DropdownMenu.Content align="end" sideOffset={8} className="z-50 w-80 rounded-lg border bg-card p-1 shadow-lg">
            <div className="px-3 py-2 text-xs font-semibold">Notifications</div>
            {(notes?.items ?? []).slice(0, 8).map((n) => (
              <DropdownMenu.Item key={n.id} onSelect={() => n.link && navigate(n.link)} className={cn("cursor-pointer rounded px-3 py-2 text-sm outline-none hover:bg-muted", !n.read && "bg-primary-soft/50")}>
                <div className="font-medium">{n.title}</div>
                {n.body && <div className="line-clamp-2 text-xs text-muted-foreground">{n.body}</div>}
              </DropdownMenu.Item>
            ))}
            {!notes?.items.length && <div className="px-3 py-6 text-center text-xs text-muted-foreground">You're all caught up.</div>}
          </DropdownMenu.Content>
        </DropdownMenu.Portal>
      </DropdownMenu.Root>
      <Avatar name={me?.full_name ?? me?.username ?? "?"} url={me?.avatar_url} size={36} />
    </header>
  );
}

export function AppShell() {
  return (
    <div className="flex h-full">
      <Sidebar />
      <div className="flex min-w-0 flex-1 flex-col">
        <Topbar />
        <main className="flex-1 overflow-y-auto">
          <Outlet />
        </main>
      </div>
    </div>
  );
}

export function PageHeader({ title, description, actions, breadcrumb }: { title: ReactNode; description?: ReactNode; actions?: ReactNode; breadcrumb?: ReactNode }) {
  return (
    <div className="mb-6">
      {breadcrumb && <div className="mb-2 flex items-center gap-1.5 text-xs text-muted-foreground">{breadcrumb}</div>}
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div className="min-w-0">
          <h1 className="text-[26px] font-bold leading-tight tracking-tight">{title}</h1>
          {description && <p className="mt-1.5 text-sm text-muted-foreground">{description}</p>}
        </div>
        {actions && <div className="flex items-center gap-2">{actions}</div>}
      </div>
    </div>
  );
}

export function Page({ children, className }: { children: ReactNode; className?: string }) {
  return <div className={cn("mx-auto max-w-[1440px] px-6 py-7 lg:px-8", className)}>{children}</div>;
}
