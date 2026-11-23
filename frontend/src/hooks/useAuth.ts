import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useCallback } from "react";
import { ApiError, get, post } from "@/lib/api";
import type { Me } from "@/lib/types";

export const ME_KEY = ["auth", "me"] as const;

export function useMe() {
  return useQuery<Me | null>({
    queryKey: ME_KEY,
    queryFn: async () => {
      try {
        return await get<Me>("/auth/me");
      } catch (e) {
        if (e instanceof ApiError && e.status === 401) return null;
        throw e;
      }
    },
    staleTime: 60_000,
    retry: false,
  });
}

/** Permission checks for UI gating only — the backend enforces every permission independently. */
export function usePermissions() {
  const { data } = useMe();
  const perms = new Set(data?.permissions ?? []);
  return { has: (p: string) => perms.has(p), any: (...ps: string[]) => ps.some((p) => perms.has(p)), me: data };
}

export function useLogout() {
  const qc = useQueryClient();
  return useCallback(async () => {
    try {
      await post("/auth/logout");
    } finally {
      qc.clear();
      window.location.assign("/login");
    }
  }, [qc]);
}
