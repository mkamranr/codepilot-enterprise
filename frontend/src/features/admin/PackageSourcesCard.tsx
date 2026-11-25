import { useQuery } from "@tanstack/react-query";
import { Save } from "lucide-react";
import { useEffect, useState } from "react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardBody, CardHeader } from "@/components/ui/card";
import { ErrorState, Skeleton } from "@/components/ui/feedback";
import { Field, Input, Switch, Textarea } from "@/components/ui/form";
import { get, put } from "@/lib/api";
import { useSave } from "./shared";

interface PackageSources {
  enabled: boolean;
  allowed_hosts: string[];
  pip_index_url: string | null;
  npm_registry: string | null;
  maven_mirror_url: string | null;
  nuget_source_url: string | null;
  ca_certificate: string | null;
  cache_enabled: boolean;
}

type UrlKey = "pip_index_url" | "npm_registry" | "maven_mirror_url" | "nuget_source_url";
const MIRRORS: [UrlKey, string, string][] = [
  ["pip_index_url", "Python index (pip)", "https://nexus.corp/repository/pypi/simple"],
  ["npm_registry", "npm registry", "https://nexus.corp/repository/npm/"],
  ["maven_mirror_url", "Maven mirror", "https://nexus.corp/repository/maven-public/"],
  ["nuget_source_url", "NuGet source", "https://nexus.corp/repository/nuget/index.json"],
];

/** Admin Settings → Configuration → Execution → Package sources (sandbox dependency step). */
export function PackageSourcesCard({ canManage }: { canManage: boolean }) {
  const { data, isLoading, error } = useQuery({ queryKey: ["admin", "package-sources"], queryFn: () => get<PackageSources>("/admin/package-sources") });
  const [form, setForm] = useState<PackageSources | null>(null);
  const [hosts, setHosts] = useState("");
  useEffect(() => { if (data) { setForm(data); setHosts(data.allowed_hosts.join("\n")); } }, [data]);
  const save = useSave(() => put<PackageSources>("/admin/package-sources", {
    ...form,
    allowed_hosts: hosts.split("\n").map((s) => s.trim()).filter(Boolean),
    ...Object.fromEntries(MIRRORS.map(([k]) => [k, form?.[k]?.trim() || null])),
    ca_certificate: form?.ca_certificate?.trim() || null,
  }), [["admin", "package-sources"]]);
  if (isLoading || !form) return error ? <ErrorState error={error} /> : <Skeleton className="h-60" />;
  const set = <K extends keyof PackageSources>(k: K, v: PackageSources[K]) => setForm({ ...form, [k]: v });
  return (
    <Card>
      <CardHeader title="Package sources"
        description="Lets the dependency step of an execution profile install project packages. It runs before the tests, in a container whose only network is the package proxy, which allows only the hosts below. Tests always run without network. Installed packages are cached per project."
        action={<div className="flex items-center gap-2">
          <Badge tone={form.enabled ? "warning" : "neutral"}>{form.enabled ? "Enabled" : "Disabled"}</Badge>
          {canManage && <Button size="sm" variant="primary" loading={save.isPending} onClick={() => save.mutate(undefined)}><Save /> Save</Button>}
        </div>} />
      <CardBody className="grid gap-4 pt-0 sm:grid-cols-2">
        {save.error && <div className="sm:col-span-2"><ErrorState error={save.error} /></div>}
        <div className="sm:col-span-2"><Switch label="Install project dependencies in sandboxes" description="Off: sandboxes never reach any network, and projects whose tests need packages fail with missing modules. Each profile's package install policy (deny, approval, allow) still applies." checked={form.enabled} disabled={!canManage} onChange={(v) => set("enabled", v)} /></div>
        <Field label="Allowed hosts" className="sm:col-span-2" hint="One per line: host (ports 443 and 80), *.domain for sub-domains, or host:port. Mirror hosts below are added automatically. For an internal mirror only, remove the public registries.">
          <Textarea disabled={!canManage} value={hosts} onChange={(e) => setHosts(e.target.value)} className="font-mono text-xs" rows={8} />
        </Field>
        {MIRRORS.map(([k, label, placeholder]) => (
          <Field key={k} label={label} hint="Optional. Empty uses the public registry.">
            <Input disabled={!canManage} value={form[k] ?? ""} placeholder={placeholder} onChange={(e) => set(k, e.target.value)} />
          </Field>
        ))}
        <Field label="CA certificate (PEM)" className="sm:col-span-2" hint="Optional: the CA of an internal mirror or a TLS-inspecting proxy. Used by pip (replaces its default bundle) and Node.js (added). For Java and .NET, add it to a derived sandbox image.">
          <Textarea disabled={!canManage} value={form.ca_certificate ?? ""} onChange={(e) => set("ca_certificate", e.target.value)} className="font-mono text-xs" rows={3} placeholder="-----BEGIN CERTIFICATE-----" />
        </Field>
        <div className="sm:col-span-2"><Switch label="Cache installed dependencies" description="Reuse them while the project's manifests and lock files are unchanged (fix iterations, later tasks). Disk budget: SANDBOX_DEPENDENCY_CACHE_MAX_MB." checked={form.cache_enabled} disabled={!canManage} onChange={(v) => set("cache_enabled", v)} /></div>
      </CardBody>
    </Card>
  );
}
