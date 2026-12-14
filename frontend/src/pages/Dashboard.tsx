import { useQuery } from "@tanstack/react-query";
import { ArrowRight, RotateCw } from "lucide-react";
import { Link } from "react-router-dom";
import { Button, Card, Empty, PageHeader, ProgressBar, StatusBadge } from "../components/ui";
import { api } from "../lib/api";
import { JOB_LABELS, STAGE_LABELS, timeAgo } from "../lib/format";
import { useAction } from "../lib/hooks";
import type { Job, Post } from "../lib/types";

interface DashboardData {
  stats: Record<string, number>;
  stages: Record<string, number>;
  recent_jobs: Job[];
  recent_posts: Post[];
}

const STAGE_ORDER = ["content_review", "ready_to_render", "rendering", "render_failed", "video_review",
  "ready_to_publish", "publishing", "scheduled", "published", "publish_failed"];

export default function Dashboard() {
  const { data, isLoading } = useQuery({
    queryKey: ["dashboard"], queryFn: () => api.get<DashboardData>("/api/dashboard"), refetchInterval: 5000,
  });
  const retry = useAction((id: number) => api.post(`/api/jobs/${id}/retry`), { success: "Job re-queued" });
  if (isLoading || !data) return null;
  const s = data.stats;
  const cards: { label: string; value: number; sub?: string; to: string }[] = [
    { label: "Generated posts", value: s.total_posts, sub: `${s.draft_posts} awaiting review`, to: "/studio" },
    { label: "Approved posts", value: s.approved_posts, to: "/studio" },
    { label: "Videos rendered", value: s.videos_rendered, sub: s.videos_failed ? `${s.videos_failed} failed` : undefined, to: "/videos" },
    { label: "Awaiting video approval", value: s.videos_awaiting_approval, to: "/videos" },
    { label: "Scheduled", value: s.scheduled_posts, to: "/publishing" },
    { label: "Published", value: s.published_posts, sub: s.publish_failed ? `${s.publish_failed} failed` : undefined, to: "/publishing" },
  ];

  return (
    <div className="space-y-6">
      <PageHeader title="Dashboard" description="Where every piece of content sits in the production pipeline."
        actions={<Link to="/studio"><Button variant="primary">Open Content Studio <ArrowRight className="size-4" /></Button></Link>} />

      <div className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-6">
        {cards.map((c) => (
          <Link key={c.label} to={c.to} className="rounded-lg border border-line bg-panel p-4 hover:border-zinc-600">
            <p className="text-xs text-muted">{c.label}</p>
            <p className="mt-1 text-2xl font-semibold tabular-nums text-zinc-50">{c.value}</p>
            {c.sub && <p className="mt-0.5 text-xs text-amber-400">{c.sub}</p>}
          </Link>
        ))}
      </div>

      <Card title="Workflow pipeline">
        {Object.keys(data.stages).length === 0 ? (
          <Empty title="Nothing in the pipeline yet">Start by generating posts in the Content Studio.</Empty>
        ) : (
          <div className="flex flex-wrap gap-2">
            {STAGE_ORDER.filter((st) => data.stages[st]).map((st) => (
              <div key={st} className="flex items-center gap-2 rounded-md border border-line bg-surface px-3 py-2">
                <StatusBadge status={st} label={STAGE_LABELS[st]} />
                <span className="text-sm font-semibold tabular-nums">{data.stages[st]}</span>
              </div>
            ))}
          </div>
        )}
      </Card>

      <div className="grid grid-cols-1 gap-5 xl:grid-cols-2">
        <Card title="Recent activity" padded={false}>
          {data.recent_jobs.length === 0 ? <div className="p-4"><Empty title="No activity yet" /></div> : (
            <ul className="divide-y divide-line">
              {data.recent_jobs.map((j) => (
                <li key={j.id} className="flex items-center gap-3 px-4 py-2.5 text-sm">
                  <StatusBadge status={j.status} />
                  <div className="min-w-0 flex-1">
                    <p className="text-zinc-200">{JOB_LABELS[j.type] ?? j.type} <span className="text-muted">#{j.id}</span></p>
                    {j.status === "running" ? <div className="mt-1 w-40"><ProgressBar value={j.progress} /></div>
                      : <p className="truncate text-xs text-muted" title={j.error ?? ""}>{j.error ?? j.progress_message}</p>}
                  </div>
                  <span className="text-xs text-muted">{timeAgo(j.created_at)}</span>
                  {(j.status === "failed" || j.status === "cancelled") && (
                    <Button size="sm" variant="ghost" onClick={() => retry.mutate(j.id)} title="Retry"><RotateCw className="size-3.5" /></Button>
                  )}
                </li>
              ))}
            </ul>
          )}
        </Card>
        <Card title="Content status" padded={false}>
          {data.recent_posts.length === 0 ? <div className="p-4"><Empty title="No posts yet" /></div> : (
            <ul className="divide-y divide-line">
              {data.recent_posts.map((p) => (
                <li key={p.id} className="flex items-center gap-3 px-4 py-2.5 text-sm">
                  <div className="min-w-0 flex-1">
                    <p className="truncate text-zinc-200">{p.title}</p>
                    <p className="truncate text-xs text-muted">{p.category} · updated {timeAgo(p.updated_at)}</p>
                  </div>
                  <StatusBadge status={p.workflow_stage} label={STAGE_LABELS[p.workflow_stage]} />
                </li>
              ))}
            </ul>
          )}
        </Card>
      </div>
    </div>
  );
}
