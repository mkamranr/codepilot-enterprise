// Admin Configuration → General (spec §13.2). Session timeout and default execution mode are shared with the
// Security and Workflow policy screens; all fields apply at runtime.
import { useQuery } from "@tanstack/react-query";
import { Save } from "lucide-react";
import { useEffect, useState } from "react";
import { Button } from "@/components/ui/button";
import { Card, CardBody } from "@/components/ui/card";
import { ErrorState, Skeleton } from "@/components/ui/feedback";
import { Field, Input, Select, Switch } from "@/components/ui/form";
import { get, put } from "@/lib/api";
import type { GeneralSettings } from "./securityTypes";
import { Section, useSave } from "./shared";

export function GeneralSettingsCard({ canManage }: { canManage: boolean }) {
  const { data, isLoading, error } = useQuery({ queryKey: ["admin", "general"], queryFn: () => get<GeneralSettings>("/admin/settings") });
  const [f, setF] = useState<GeneralSettings | null>(null);
  useEffect(() => { if (data) setF(data); }, [data]);
  const save = useSave(() => put<GeneralSettings>("/admin/settings", f), [["admin", "general"], ["admin", "access-policy"], ["admin", "policy", "workflow"], ["policies"]]);
  if (isLoading || !f) return error ? <ErrorState error={error} /> : <Skeleton className="h-64" />;
  const set = <K extends keyof GeneralSettings>(k: K, v: GeneralSettings[K]) => setF({ ...f, [k]: v });
  const text = (k: "application_name" | "organization_name" | "default_timezone" | "default_language") =>
    ({ disabled: !canManage, value: f[k], onChange: (e: React.ChangeEvent<HTMLInputElement>) => set(k, e.target.value) });
  return (
    <Section title="General" description="Platform-wide settings."
      action={canManage ? <Button variant="primary" loading={save.isPending} onClick={() => save.mutate(undefined)}><Save />Save</Button> : undefined}>
      {save.error && <ErrorState error={save.error} />}
      <Card>
        <CardBody className="grid gap-4 pt-5 sm:grid-cols-2 lg:grid-cols-3">
          <Field label="Application name"><Input {...text("application_name")} /></Field>
          <Field label="Organization name"><Input {...text("organization_name")} /></Field>
          <Field label="Application URL" hint="Public URL users open."><Input disabled={!canManage} value={f.application_url ?? ""} onChange={(e) => set("application_url", e.target.value || null)} placeholder="https://codepilot.example.com" /></Field>
          <Field label="Default timezone"><Input {...text("default_timezone")} /></Field>
          <Field label="Default language"><Input {...text("default_language")} /></Field>
          <Field label="Default theme"><Select disabled={!canManage} value={f.default_theme} onChange={(e) => set("default_theme", e.target.value as GeneralSettings["default_theme"])}><option value="light">Light</option><option value="dark">Dark</option></Select></Field>
          <Field label="Session timeout (hours)" hint="Absolute session lifetime."><Input type="number" min={1} max={720} disabled={!canManage} value={f.session_timeout_hours} onChange={(e) => set("session_timeout_hours", Number(e.target.value))} /></Field>
          <Field label="Maximum concurrent tasks" hint="Organization-wide; per-user limit is in the security policy."><Input type="number" min={1} disabled={!canManage} value={f.maximum_concurrent_tasks} onChange={(e) => set("maximum_concurrent_tasks", Number(e.target.value))} /></Field>
          <Field label="Default execution mode" hint="Same as the workflow policy default.">
            <Select disabled={!canManage} value={f.default_execution_mode} onChange={(e) => set("default_execution_mode", e.target.value as GeneralSettings["default_execution_mode"])}>
              <option value="assisted">Assisted</option><option value="supervised">Supervised</option><option value="autonomous">Autonomous</option>
            </Select>
          </Field>
          <div className="sm:col-span-2 lg:col-span-3 grid gap-x-8 sm:grid-cols-2">
            <Switch label="Allow new users" description="When off, only existing users and bootstrap administrators can sign in with GitLab." checked={f.registration_enabled} disabled={!canManage} onChange={(v) => set("registration_enabled", v)} />
            <Switch label="Maintenance mode" description="Only administrators can start new tasks; running tasks continue." checked={f.maintenance_mode} disabled={!canManage} onChange={(v) => set("maintenance_mode", v)} />
          </div>
        </CardBody>
      </Card>
    </Section>
  );
}
