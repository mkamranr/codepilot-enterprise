import { useQuery } from "@tanstack/react-query";
import { Save } from "lucide-react";
import { useEffect, useState } from "react";
import { Button } from "@/components/ui/button";
import { Card, CardBody } from "@/components/ui/card";
import { ErrorState, Skeleton } from "@/components/ui/feedback";
import { Field, Input, Select, Switch, Textarea } from "@/components/ui/form";
import { get, put } from "@/lib/api";
import type { IndexingSettings } from "@/lib/types";
import { Section, useSave } from "./shared";

interface ModelOption { id: string; name: string; model_identifier: string; provider_name: string; enabled: boolean }

/** Admin Settings → Configuration → Repository Indexing. Applies on the next index run / search (no restart). */
export function IndexingTab({ canManage }: { canManage: boolean }) {
  const { data, isLoading, error } = useQuery({ queryKey: ["admin", "indexing"], queryFn: () => get<IndexingSettings>("/admin/indexing") });
  const models = useQuery({ queryKey: ["admin", "models"], queryFn: () => get<ModelOption[]>("/admin/ai/models") });
  const [form, setForm] = useState<IndexingSettings | null>(null);
  const [excludes, setExcludes] = useState("");
  useEffect(() => { if (data) { setForm(data); setExcludes(data.exclude_patterns.join("\n")); } }, [data]);
  const save = useSave(() => put<IndexingSettings>("/admin/indexing", { ...form, exclude_patterns: excludes.split("\n").map((s) => s.trim()).filter(Boolean) }), [["admin", "indexing"]]);
  if (isLoading || !form) return error ? <ErrorState error={error} /> : <Skeleton className="h-80" />;
  const set = <K extends keyof IndexingSettings>(k: K, v: IndexingSettings[K]) => setForm({ ...form, [k]: v });
  const num = (k: "embedding_batch_size" | "chunk_max_lines" | "chunk_overlap_lines" | "max_files" | "auto_refresh_minutes") =>
    ({ type: "number", disabled: !canManage, value: form[k], onChange: (e: React.ChangeEvent<HTMLInputElement>) => set(k, Number(e.target.value)) });
  return (
    <Section title="Repository indexing" description="Persistent, incremental index of repositories: symbols, dependencies, full-text and (with an embedding model) semantic search. Agents use it to find relevant code; content is always re-checked against the task's own checkout."
      action={canManage ? <Button variant="primary" loading={save.isPending} onClick={() => save.mutate(undefined)}><Save /> Save</Button> : undefined}>
      {save.error && <ErrorState error={save.error} />}
      <Card>
        <CardBody className="grid gap-4 pt-5 sm:grid-cols-2">
          <div className="sm:col-span-2"><Switch label="Enable repository indexing" description="Users with access to a project can index its branches. Indexing runs with the requesting user's own GitLab permissions." checked={form.enabled} disabled={!canManage} onChange={(v) => set("enabled", v)} /></div>
          <Field label="Embedding model" className="sm:col-span-2" hint="Any model profile served by an OpenAI-compatible /v1/embeddings endpoint (e.g. a vLLM embedding model). Without one, keyword, symbol, file and dependency search still work. Changing the model re-embeds on the next run.">
            <Select disabled={!canManage} value={form.embedding_model_profile_id ?? ""} onChange={(e) => set("embedding_model_profile_id", e.target.value || null)}>
              <option value="">None — semantic search off</option>
              {(models.data ?? []).map((m) => <option key={m.id} value={m.id} disabled={!m.enabled}>{m.name} — {m.model_identifier} ({m.provider_name}){m.enabled ? "" : " · disabled"}</option>)}
            </Select>
          </Field>
          <Field label="Embedding batch size"><Input {...num("embedding_batch_size")} min={1} max={512} /></Field>
          <Field label="Auto-refresh (minutes)" hint="Re-index indexed branches when they change. 0 = off."><Input {...num("auto_refresh_minutes")} min={0} /></Field>
          <Field label="Chunk size (lines)" hint="Upper bound; code is split along functions and classes first."><Input {...num("chunk_max_lines")} min={20} max={1000} /></Field>
          <Field label="Chunk overlap (lines)"><Input {...num("chunk_overlap_lines")} min={0} max={200} /></Field>
          <Field label="Maximum files per repository"><Input {...num("max_files")} min={100} /></Field>
          <Field label="Additional exclusions" className="sm:col-span-2" hint=".gitignore, .dockerignore, dependency/build folders, binaries and sensitive files (security policy) are always excluded. One gitignore-style pattern per line.">
            <Textarea disabled={!canManage} value={excludes} onChange={(e) => setExcludes(e.target.value)} className="font-mono text-xs" placeholder={"docs/\n*.generated.ts"} />
          </Field>
        </CardBody>
      </Card>
    </Section>
  );
}
