// Structured editor for the organization security policy (spec §13.9). Every field is enforced by the backend.
import { useQuery } from "@tanstack/react-query";
import { Braces, Save } from "lucide-react";
import { useEffect, useState } from "react";
import { Button } from "@/components/ui/button";
import { Card, CardBody, CardHeader } from "@/components/ui/card";
import { ErrorState, Skeleton } from "@/components/ui/feedback";
import { Field, Input, Select, Switch, Textarea } from "@/components/ui/form";
import { get, put } from "@/lib/api";
import { JsonEditor, Section, tryParse, useSave } from "./shared";

type Policy = Record<string, unknown>;
interface PolicyDoc { settings: Policy; effective: Policy; defaults: Policy }

const TOGGLES: [string, string, string][] = [
  ["secret_scanning_enabled", "Secret scanning", "Reject generated code containing credentials and block commits/merge requests whose added lines contain secrets."],
  ["require_approval_dependency_changes", "Approve dependency changes", "Changes to package manifests and lock files need a human approval."],
  ["require_approval_migrations", "Approve database migrations", "Migration files need a human approval."],
  ["require_approval_security_changes", "Approve auth & security changes", "Files matching the security paths below need a human approval."],
  ["restrict_autonomous_execution", "Restrict autonomous execution", "Only users with the “Autonomous execution” permission may run tasks without checkpoints."],
];

const LISTS: [string, string, string][] = [
  ["protected_branch_patterns", "Protected branches", "CodePilot never commits to these (GitLab-protected branches are always included)."],
  ["sensitive_file_patterns", "Sensitive files", "Never read, indexed or sent to a model."],
  ["dependency_file_patterns", "Dependency files", "Matched for dependency-change approval."],
  ["migration_patterns", "Migration paths", "Matched for migration approval."],
  ["security_path_patterns", "Security-sensitive paths", "Matched for auth & security approval."],
  ["allowed_group_paths", "Allowed GitLab groups", "Empty = every project the user can access."],
];

const lines = (v: unknown) => (Array.isArray(v) ? v.join("\n") : "");
const parseLines = (s: string) => s.split("\n").map((x) => x.trim()).filter(Boolean);

export function SecurityPolicyForm({ canManage }: { canManage: boolean }) {
  const { data, isLoading, error } = useQuery({ queryKey: ["admin", "policy", "security"], queryFn: () => get<PolicyDoc>("/admin/security-policies") });
  const [p, setP] = useState<Policy | null>(null);
  const [text, setText] = useState<Record<string, string>>({});
  const [advanced, setAdvanced] = useState(false);
  const [json, setJson] = useState("");
  useEffect(() => {
    if (!data) return;
    setP(data.effective);
    setText(Object.fromEntries([...LISTS.map(([k]) => [k, lines(data.effective[k])]), ["allowed_project_ids", lines(data.effective.allowed_project_ids)]]));
    setJson(JSON.stringify(data.effective, null, 2));
  }, [data]);
  const build = (): Policy => ({
    ...p,
    ...Object.fromEntries(LISTS.map(([k]) => [k, parseLines(text[k] ?? "")])),
    allowed_project_ids: parseLines(text.allowed_project_ids ?? "").map(Number).filter((n) => Number.isInteger(n) && n > 0),
  });
  const parsed = tryParse(json);
  const save = useSave((body: unknown) => put("/admin/security-policies", body), [["admin", "policy", "security"]]);
  if (isLoading || !p) return error ? <ErrorState error={error} /> : <Skeleton className="h-96" />;
  const num = (k: string) => ({ type: "number", disabled: !canManage, value: Number(p[k]), onChange: (e: React.ChangeEvent<HTMLInputElement>) => setP({ ...p, [k]: Number(e.target.value) }) });
  const onSave = () => (advanced ? parsed.ok && save.mutate(parsed.value) : save.mutate(build()));
  return (
    <Section title="Security policy" description="Organization-wide. Enforced in the backend for every task, sandbox run and GitLab write."
      action={<div className="flex gap-2">
        <Button size="sm" variant="ghost" onClick={() => { if (!advanced) setJson(JSON.stringify(build(), null, 2)); setAdvanced(!advanced); }}><Braces />{advanced ? "Form" : "JSON"}</Button>
        {canManage && <Button variant="primary" size="sm" disabled={advanced && !parsed.ok} loading={save.isPending} onClick={onSave}><Save />Save security policy</Button>}
      </div>}>
      {save.error && <ErrorState error={save.error} />}
      {advanced ? (
        <Card><CardBody className="space-y-2 pt-5">
          <JsonEditor value={json} onChange={setJson} invalid={!parsed.ok} rows={28} />
          {!parsed.ok && <p className="text-xs text-danger">{parsed.error}</p>}
        </CardBody></Card>
      ) : (
        <div className="grid gap-5 lg:grid-cols-2">
          <Card>
            <CardHeader title="Guards & approvals" />
            <CardBody className="divide-y pt-0">
              {TOGGLES.map(([k, label, desc]) => <Switch key={k} label={label} description={desc} checked={Boolean(p[k])} disabled={!canManage} onChange={(v) => setP({ ...p, [k]: v })} />)}
              <div className="grid gap-3 pt-3 sm:grid-cols-2">
                <Field label="Sandbox network access" hint="Applies to execution profiles that allow networking.">
                  <Select aria-label="Sandbox network access" disabled={!canManage} value={String(p.network_access_policy)} onChange={(e) => setP({ ...p, network_access_policy: e.target.value })}>
                    <option value="deny">Deny — never</option><option value="approval">Ask — require approval per run</option><option value="allow">Allow</option>
                  </Select>
                </Field>
                <Field label="Concurrent tasks per user"><Input {...num("max_concurrent_tasks_per_user")} min={1} /></Field>
                <Field label="Max file size (KB)" hint="Larger files are skipped."><Input {...num("max_file_size_kb")} min={1} /></Field>
                <Field label="Max repository size (MB)"><Input {...num("max_repository_size_mb")} min={1} /></Field>
              </div>
            </CardBody>
          </Card>
          <Card>
            <CardHeader title="Paths & scope" description="One pattern per line (glob syntax)." />
            <CardBody className="grid gap-3 pt-0 sm:grid-cols-2">
              {LISTS.map(([k, label, hint]) => (
                <Field key={k} label={label} hint={hint}><Textarea aria-label={label} rows={4} disabled={!canManage} className="font-mono text-xs" value={text[k] ?? ""} onChange={(e) => setText({ ...text, [k]: e.target.value })} /></Field>
              ))}
              <Field label="Allowed GitLab project ids" hint="Numeric ids, one per line. Empty = no restriction." className="sm:col-span-2">
                <Textarea aria-label="Allowed GitLab project ids" rows={2} disabled={!canManage} className="font-mono text-xs" value={text.allowed_project_ids ?? ""} onChange={(e) => setText({ ...text, allowed_project_ids: e.target.value })} />
              </Field>
            </CardBody>
          </Card>
        </div>
      )}
    </Section>
  );
}
