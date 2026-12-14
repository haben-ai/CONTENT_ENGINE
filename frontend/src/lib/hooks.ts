import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef } from "react";
import { api } from "./api";
import type { Job, MusicTrack, Profile, SystemStatus, Template } from "./types";
import { useToast } from "../components/ui";

export const useProfile = () => useQuery({ queryKey: ["profile"], queryFn: () => api.get<Profile>("/api/profile") });
export const useTemplates = () => useQuery({ queryKey: ["templates"], queryFn: () => api.get<Template[]>("/api/templates") });
export const useMusic = () => useQuery({ queryKey: ["music"], queryFn: () => api.get<MusicTrack[]>("/api/music") });
export const useSystemStatus = () =>
  useQuery({ queryKey: ["system"], queryFn: () => api.get<SystemStatus>("/api/system/status"), staleTime: 60_000 });

/** Active (queued/running) jobs, polled while any exist. Invalidates data when jobs finish. */
export function useActiveJobs() {
  const qc = useQueryClient();
  const toast = useToast();
  const seen = useRef<Map<number, string>>(new Map());
  const q = useQuery({
    queryKey: ["jobs", "active"],
    queryFn: () => api.get<Job[]>("/api/jobs?status=queued,running&limit=100"),
    refetchInterval: (query) => ((query.state.data?.length ?? 0) > 0 ? 1500 : 5000),
  });
  useEffect(() => {
    const current = new Map((q.data ?? []).map((j) => [j.id, j.type]));
    const finished = [...seen.current.keys()].filter((id) => !current.has(id));
    if (finished.length) {
      api.get<Job[]>(`/api/jobs?ids=${finished.join(",")}`).then((jobs) => {
        for (const j of jobs) {
          if (j.status === "failed") toast(`${j.type.replace(/_/g, " ")} failed: ${j.error ?? "unknown error"}`, "error");
          if (j.status === "succeeded" && j.type === "generate_posts") {
            const r = j.result as { created?: number; requested?: number } | null;
            toast(`Generated ${r?.created ?? 0} of ${r?.requested ?? 0} posts`, "success");
          }
        }
      });
      for (const key of ["posts", "videos", "dashboard", "styles", "publications", "analytics"]) {
        qc.invalidateQueries({ queryKey: [key] });
      }
    }
    seen.current = current;
  }, [q.data, qc, toast]);
  return q;
}

/** Mutation helper that toasts errors and invalidates the given query keys on success. */
export function useAction<TArgs, TResult = unknown>(
  fn: (args: TArgs) => Promise<TResult>,
  opts: { invalidate?: string[]; success?: string | ((r: TResult) => string); onSuccess?: (r: TResult) => void } = {},
) {
  const qc = useQueryClient();
  const toast = useToast();
  return useMutation({
    mutationFn: fn,
    onSuccess: (r) => {
      for (const key of [...(opts.invalidate ?? []), "dashboard", "jobs"]) qc.invalidateQueries({ queryKey: [key] });
      if (opts.success) toast(typeof opts.success === "function" ? opts.success(r) : opts.success, "success");
      opts.onSuccess?.(r);
    },
    onError: (e: Error) => toast(e.message, "error"),
  });
}
