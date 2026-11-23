import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { createColumnHelper, flexRender, getCoreRowModel, useReactTable, type SortingState } from "@tanstack/react-table";
import { ArrowUpDown, ExternalLink, FolderGit2, Search, Star } from "lucide-react";
import { useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { Page, PageHeader } from "@/components/layout/AppShell";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { EmptyState, ErrorState, Skeleton } from "@/components/ui/feedback";
import { Input } from "@/components/ui/form";
import { get, post } from "@/lib/api";
import type { Page as PageT, Project } from "@/lib/types";
import { cn, timeAgo } from "@/lib/utils";

const col = createColumnHelper<Project>();
const SORT_FIELD: Record<string, string> = { name: "name", last_activity_at: "last_activity_at" };

export function ProjectsPage() {
  const [params, setParams] = useSearchParams();
  const search = params.get("search") ?? "";
  const [page, setPage] = useState(1);
  const [sorting, setSorting] = useState<SortingState>([{ id: "last_activity_at", desc: true }]);
  const [favoritesOnly, setFavoritesOnly] = useState(false);
  const qc = useQueryClient();
  const sort = sorting[0];
  const { data, isLoading, error, refetch } = useQuery({
    queryKey: ["projects", search, page, sort?.id, sort?.desc],
    queryFn: () => get<PageT<Project>>("/gitlab/projects", { search, page, per_page: 20, order_by: SORT_FIELD[sort?.id ?? ""] ?? "last_activity_at", sort: sort?.desc ? "desc" : "asc" }),
    placeholderData: keepPreviousData,
  });
  const favorite = useMutation({
    mutationFn: (p: Project) => post(`/gitlab/projects/${p.gitlab_project_id}/preferences`, { favorite: !p.favorite }),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ["projects"] }),
  });

  const columns = useMemo(() => [
    col.display({
      id: "fav", header: "", cell: ({ row }) => (
        <button aria-label={row.original.favorite ? "Unfavorite" : "Favorite"} onClick={() => favorite.mutate(row.original)} className="text-muted-foreground hover:text-warning">
          <Star className={cn("size-4", row.original.favorite && "fill-warning text-warning")} />
        </button>
      ),
    }),
    col.accessor("name", {
      header: "Project", enableSorting: true, cell: ({ row }) => (
        <Link to={`/projects/${row.original.gitlab_project_id}`} className="flex items-center gap-3">
          <div className="flex size-8 shrink-0 items-center justify-center rounded-md bg-primary-soft text-sm font-semibold text-primary">{row.original.name[0]?.toUpperCase()}</div>
          <div className="min-w-0"><div className="truncate font-medium hover:text-primary">{row.original.name}</div><div className="truncate text-xs text-muted-foreground">{row.original.path_with_namespace}</div></div>
        </Link>
      ),
    }),
    col.accessor("description", { header: "Description", enableSorting: false, cell: (c) => <span className="line-clamp-1 max-w-sm text-muted-foreground">{c.getValue() ?? "—"}</span> }),
    col.accessor("default_branch", { header: "Default branch", enableSorting: false, cell: (c) => <code className="rounded bg-muted px-1.5 py-0.5 text-xs">{c.getValue() ?? "—"}</code> }),
    col.accessor("access_level_name", { header: "Your access", enableSorting: false, cell: ({ row }) => <Badge tone={row.original.access_level >= 30 ? "success" : "neutral"}>{row.original.access_level_name}</Badge> }),
    col.accessor("last_activity_at", { header: "Last activity", enableSorting: true, cell: (c) => <span className="text-xs text-muted-foreground">{timeAgo(c.getValue())}</span> }),
    col.display({ id: "open", header: "", cell: ({ row }) => row.original.web_url ? <a href={row.original.web_url} target="_blank" rel="noreferrer" aria-label="Open in GitLab" className="text-muted-foreground hover:text-primary"><ExternalLink className="size-4" /></a> : null }),
  ], [favorite]);

  const rows = useMemo(() => (data?.items ?? []).filter((p) => !favoritesOnly || p.favorite), [data, favoritesOnly]);
  const table = useReactTable({ data: rows, columns, state: { sorting }, onSortingChange: setSorting, manualSorting: true, getCoreRowModel: getCoreRowModel() });

  return (
    <Page>
      <PageHeader title="Projects" description="GitLab projects you have access to — listed with your own GitLab permissions." />
      <Card>
        <div className="flex flex-wrap items-center gap-3 border-b px-4 py-3">
          <div className="relative w-80">
            <Search className="absolute left-2.5 top-2.5 size-4 text-muted-foreground" />
            <Input placeholder="Search projects…" className="pl-8" defaultValue={search}
              onChange={(e) => { setParams(e.target.value ? { search: e.target.value } : {}); setPage(1); }} aria-label="Search projects" />
          </div>
          <Button size="sm" variant={favoritesOnly ? "primary" : "secondary"} onClick={() => setFavoritesOnly((f) => !f)}><Star /> Favorites</Button>
          <span className="ml-auto text-xs text-muted-foreground">{data?.total ?? "—"} projects</span>
        </div>
        {error && <div className="p-4"><ErrorState error={error} retry={refetch} /></div>}
        {isLoading ? <div className="space-y-2 p-4">{[0, 1, 2, 3, 4].map((i) => <Skeleton key={i} className="h-12" />)}</div>
          : rows.length === 0 ? <EmptyState icon={<FolderGit2 />} title="No projects found" description="Only projects your GitLab account can access are listed." /> : (
            <div className="overflow-x-auto">
              <table className="w-full text-sm">
                <thead className="border-b text-left text-xs text-muted-foreground">
                  {table.getHeaderGroups().map((hg) => (
                    <tr key={hg.id}>
                      {hg.headers.map((h) => (
                        <th key={h.id} className="px-4 py-2.5 font-medium">
                          {h.column.getCanSort() ? (
                            <button className="inline-flex items-center gap-1 hover:text-foreground" onClick={h.column.getToggleSortingHandler()}>
                              {flexRender(h.column.columnDef.header, h.getContext())}<ArrowUpDown className="size-3" />
                            </button>
                          ) : flexRender(h.column.columnDef.header, h.getContext())}
                        </th>
                      ))}
                    </tr>
                  ))}
                </thead>
                <tbody className="divide-y">
                  {table.getRowModel().rows.map((r) => (
                    <tr key={r.id} className="hover:bg-muted/40">
                      {r.getVisibleCells().map((c) => <td key={c.id} className="px-4 py-3">{flexRender(c.column.columnDef.cell, c.getContext())}</td>)}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        {data && (data.next_page || page > 1) && (
          <div className="flex justify-end gap-2 border-t px-4 py-3">
            <Button size="sm" disabled={page <= 1} onClick={() => setPage(page - 1)}>Previous</Button>
            <Button size="sm" disabled={!data.next_page} onClick={() => setPage(page + 1)}>Next</Button>
          </div>
        )}
      </Card>
    </Page>
  );
}
