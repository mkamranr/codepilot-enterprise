import { DiffEditor, type MonacoDiffEditor } from "@monaco-editor/react";
import { useQuery } from "@tanstack/react-query";
import { ArrowDown, ArrowUp, Columns2, FileCode2, FilePlus2, FileX2, MessageSquareText, Rows2 } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { EmptyState, ErrorState, Skeleton } from "@/components/ui/feedback";
import { Select } from "@/components/ui/form";
import { taskKeys } from "@/hooks/useTaskEventStream";
import { get } from "@/lib/api";
import { languageFor } from "@/lib/monaco";
import { useUiStore } from "@/lib/store";
import type { ChangeFile, ChangesResponse, Task } from "@/lib/types";
import { cn } from "@/lib/utils";

const TYPE = {
  added: { icon: <FilePlus2 className="size-4 text-success" />, letter: "A", tone: "success" as const },
  modified: { icon: <FileCode2 className="size-4 text-warning" />, letter: "M", tone: "warning" as const },
  deleted: { icon: <FileX2 className="size-4 text-danger" />, letter: "D", tone: "danger" as const },
};

export default function ChangesTab({ task, focus }: { task: Task; focus?: { path: string; line?: number | null } | null }) {
  const [iteration, setIteration] = useState<number | undefined>();
  const { data, isLoading, error, refetch } = useQuery({
    queryKey: [...taskKeys.changes(task.id), iteration ?? "latest"],
    queryFn: () => get<ChangesResponse>(`/tasks/${task.id}/changes`, { iteration }),
  });
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const files = useMemo(() => data?.files ?? [], [data]);
  const selected = files.find((f) => f.id === selectedId) ?? files[0];

  useEffect(() => {
    if (focus) {
      const match = files.find((f) => f.file_path === focus.path);
      if (match) setSelectedId(match.id);
    }
  }, [focus, files]);

  const { data: detail, isLoading: loadingDetail } = useQuery({
    queryKey: [...taskKeys.changes(task.id), "file", selected?.id],
    queryFn: () => get<ChangeFile>(`/tasks/${task.id}/changes/${selected!.id}`),
    enabled: Boolean(selected),
  });

  if (isLoading) return <Skeleton className="h-[520px]" />;
  if (error) return <ErrorState error={error} retry={refetch} />;
  if (!files.length) return <Card><EmptyState icon={<FileCode2 />} title="No code changes yet" description="Changes made by the Coding Agent appear here, with a side-by-side diff for every file." /></Card>;

  return (
    <div className="grid gap-4 lg:grid-cols-[280px_1fr]">
      <Card className="flex max-h-[680px] flex-col overflow-hidden">
        <div className="space-y-2 border-b px-4 py-3">
          <div className="flex items-center justify-between text-xs">
            <span className="font-semibold">{data!.totals.files} files changed</span>
            <span className="font-mono"><span className="text-success">+{data!.totals.additions}</span> <span className="text-danger">−{data!.totals.deletions}</span></span>
          </div>
          {data!.iterations.length > 1 && (
            <Select aria-label="Iteration" value={data!.iteration ?? ""} onChange={(e) => { setIteration(Number(e.target.value)); setSelectedId(null); }} className="h-8 text-xs">
              {data!.iterations.map((i) => <option key={i} value={i}>Iteration {i}{i === Math.max(...data!.iterations) ? " (latest)" : ""}</option>)}
            </Select>
          )}
        </div>
        <ul className="flex-1 overflow-y-auto p-2" aria-label="Changed files">
          {files.map((f) => {
            const t = TYPE[f.change_type];
            const name = f.file_path.split("/").pop();
            const dir = f.file_path.slice(0, f.file_path.length - (name?.length ?? 0));
            return (
              <li key={f.id}>
                <button onClick={() => setSelectedId(f.id)} aria-current={selected?.id === f.id}
                  className={cn("flex w-full items-center gap-2 rounded-md px-2 py-1.5 text-left text-sm", selected?.id === f.id ? "bg-primary-soft" : "hover:bg-muted")}>
                  {t.icon}
                  <span className="min-w-0 flex-1 truncate" title={f.file_path}><span className="text-muted-foreground">{dir}</span>{name}</span>
                  <span className="font-mono text-[11px]"><span className="text-success">+{f.additions}</span> <span className="text-danger">−{f.deletions}</span></span>
                </button>
              </li>
            );
          })}
        </ul>
      </Card>
      {selected && <DiffPanel file={detail ?? selected} loading={loadingDetail} focusLine={focus?.path === selected.file_path ? focus.line : null} />}
    </div>
  );
}

function DiffPanel({ file, loading, focusLine }: { file: ChangeFile; loading: boolean; focusLine?: number | null }) {
  const mode = useUiStore((s) => s.diffMode);
  const setMode = useUiStore((s) => s.setDiffMode);
  const editorRef = useRef<MonacoDiffEditor | null>(null);
  const t = TYPE[file.change_type];

  const jump = (dir: 1 | -1) => {
    const ed = editorRef.current;
    if (!ed) return;
    const changes = ed.getLineChanges() ?? [];
    const current = ed.getModifiedEditor().getPosition()?.lineNumber ?? 0;
    const lines = changes.map((c) => Math.max(1, c.modifiedStartLineNumber));
    const target = dir === 1 ? lines.find((l) => l > current) ?? lines[0] : [...lines].reverse().find((l) => l < current) ?? lines[lines.length - 1];
    if (target) {
      ed.getModifiedEditor().setPosition({ lineNumber: target, column: 1 });
      ed.getModifiedEditor().revealLineInCenter(target);
    }
  };

  useEffect(() => {
    if (focusLine && editorRef.current) {
      editorRef.current.getModifiedEditor().revealLineInCenter(focusLine);
      editorRef.current.getModifiedEditor().setPosition({ lineNumber: focusLine, column: 1 });
    }
  }, [focusLine, file.id]);

  return (
    <Card className="flex min-w-0 flex-col overflow-hidden">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b px-4 py-2.5">
        <div className="flex min-w-0 items-center gap-2">
          <Badge tone={t.tone} className="font-mono">{t.letter}</Badge>
          <code className="truncate text-sm">{file.file_path}</code>
        </div>
        <div className="flex items-center gap-1">
          <Button size="icon" variant="ghost" onClick={() => jump(-1)} aria-label="Previous change"><ArrowUp /></Button>
          <Button size="icon" variant="ghost" onClick={() => jump(1)} aria-label="Next change"><ArrowDown /></Button>
          <div className="ml-1 flex rounded-md border p-0.5">
            <button onClick={() => setMode("split")} aria-pressed={mode === "split"} className={cn("rounded px-2 py-1 text-xs", mode === "split" && "bg-muted font-medium")}><Columns2 className="inline size-3.5" /> Split</button>
            <button onClick={() => setMode("unified")} aria-pressed={mode === "unified"} className={cn("rounded px-2 py-1 text-xs", mode === "unified" && "bg-muted font-medium")}><Rows2 className="inline size-3.5" /> Unified</button>
          </div>
        </div>
      </div>
      {file.explanation && (
        <div className="flex gap-2 border-b bg-primary-soft/60 px-4 py-2 text-sm">
          <MessageSquareText className="mt-0.5 size-4 shrink-0 text-primary" />
          <span><span className="font-medium text-primary">Coding Agent: </span>{file.explanation}</span>
        </div>
      )}
      <div className="h-[600px]">
        {loading || file.original_content === undefined ? <Skeleton className="m-4 h-[560px]" /> : (
          <DiffEditor
            original={file.original_content ?? ""}
            modified={file.new_content ?? ""}
            language={languageFor(file.file_path)}
            onMount={(ed) => { editorRef.current = ed; }}
            options={{
              readOnly: true, renderSideBySide: mode === "split", minimap: { enabled: false }, fontSize: 12.5,
              scrollBeyondLastLine: false, renderOverviewRuler: true, originalEditable: false, automaticLayout: true,
              hideUnchangedRegions: { enabled: true, contextLineCount: 4, minimumLineCount: 6 },
            }}
          />
        )}
      </div>
    </Card>
  );
}
