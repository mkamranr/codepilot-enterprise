// Types for the Phase 7 administration screens (users, roles, sessions, sign-in policy, audit, monitoring).

export interface AdminUser {
  id: string; username: string; full_name: string | null; email: string | null; avatar_url: string | null;
  role: string; role_display_name: string; is_active: boolean; is_local: boolean; locked_until: string | null;
  active_sessions: number; last_login_at: string | null; created_at: string | null;
}

export interface PermissionInfo { name: string; group: string; label: string; description: string; sensitive: boolean }

export interface AdminRole {
  id: string; name: string; display_name: string; description: string | null; permissions: string[];
  is_system: boolean; user_count: number; editable: boolean; deletable: boolean; read_only_reason: string | null;
}

export interface RolesResponse { permissions: string[]; catalogue: PermissionInfo[]; roles: AdminRole[] }

export interface SessionRow {
  id: string; ip_address: string | null; user_agent: string | null; method?: "gitlab" | "local";
  created_at: string; last_seen_at: string; expires_at: string; current: boolean;
}

export interface AccessPolicy {
  session_lifetime_hours: number; idle_timeout_minutes: number; max_sessions_per_user: number;
  lockout_threshold: number; lockout_minutes: number;
}

export interface AuditRow {
  id: string; created_at: string; action: string; user: string | null; outcome: "success" | "failure" | "denied" | string;
  resource_type: string | null; resource_id: string | null; ip_address: string | null; metadata: Record<string, unknown>;
}

export interface SecurityOverview {
  window_hours: number;
  counts: { failed_logins: number; account_lockouts: number; permission_denied: number; csrf_failures: number; rate_limited: number; secrets_blocked: number };
  active_sessions: number;
  locked_users: { id: string; username: string; locked_until: string }[];
  privileged_users: { id: string; username: string; role: string; is_local: boolean; last_login_at: string | null }[];
  top_source_ips: { ip_address: string; events: number }[];
  recent_events: AuditRow[];
  encryption: { primary_key_id: string; secrets_on_retired_keys: number };
}

export interface GeneralSettings {
  application_name: string; application_url: string | null; organization_name: string; default_timezone: string;
  default_language: string; session_timeout_hours: number; maximum_concurrent_tasks: number;
  default_execution_mode: "assisted" | "supervised" | "autonomous"; maintenance_mode: boolean;
  registration_enabled: boolean; default_theme: "light" | "dark";
}
