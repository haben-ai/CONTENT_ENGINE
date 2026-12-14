import { useQuery } from "@tanstack/react-query";
import { BarChart3, ExternalLink, RefreshCw } from "lucide-react";
import { useState } from "react";
import { Button, Card, cx, Empty, PageHeader, Select } from "../components/ui";
import { api } from "../lib/api";
import { formatDate, formatNumber, timeAgo } from "../lib/format";
import { useAction } from "../lib/hooks";
import type { MetricsSnapshot, Publication } from "../lib/types";

interface Overview {
  posts: Publication[];
  totals: Record<string, number | null>;
  posts_reporting: Record<string, number>;
  tracked_posts: number;
  posts_with_data: number;
}

const METRICS: { key: keyof MetricsSnapshot; label: string; fmt?: (v: number) => string }[] = [
  { key: "views", label: "Views" },
  { key: "reach", label: "Reach" },
  { key: "reactions", label: "Reactions" },
  { key: "comments", label: "Comments" },
  { key: "shares", label: "Shares" },
  { key: "avg_watch_time_ms", label: "Avg. watch time", fmt: (v) => `${(v / 1000).toFixed(1)}s` },
  { key: "total_watch_time_ms", label: "Total watch time", fmt: (v) => `${(v / 60000).toFixed(1)} min` },
];

function show(v: number | null | undefined, fmt?: (v: number) => string) {
  return v == null ? <span className="text-zinc-600" title="Not provided by the Meta API for this post">n/a</span> : fmt ? fmt(v) : formatNumber(v);
}

export default function Analytics() {
  const { data } = useQuery({ queryKey: ["analytics"], queryFn: () => api.get<Overview>("/api/analytics") });
  const [metric, setMetric] = useState<keyof MetricsSnapshot>("views");
  const refresh = useAction((id?: number) => api.post(`/api/analytics/refresh${id ? `?published_post_id=${id}` : ""}`),
    { invalidate: ["analytics"], success: "Collecting metrics from Facebook…" });
  const posts = data?.posts ?? [];

  return (
    <div className="space-y-6">
      <PageHeader title="Analytics"
        description="Metrics come straight from the Meta Graph API. Values the API does not return for a post are shown as n/a, never estimated."
        actions={<Button disabled={!posts.length} loading={refresh.isPending} onClick={() => refresh.mutate(undefined)}><RefreshCw className="size-4" />Refresh all</Button>} />

      {posts.length === 0 ? (
        <Empty icon={<BarChart3 className="size-6" />} title="No published posts to track">Once videos are published through the Meta API, their metrics are collected automatically every few hours.</Empty>
      ) : (
        <>
          <div className="grid grid-cols-2 gap-3 md:grid-cols-4 xl:grid-cols-7">
            {METRICS.map((m) => (
              <div key={m.key} className="rounded-lg border border-line bg-panel p-3">
                <p className="text-xs text-muted">{m.label}</p>
                <p className="mt-1 text-xl font-semibold tabular-nums">{show(data!.totals[m.key] ?? null, m.fmt)}</p>
                <p className="text-[11px] text-zinc-600">{data!.posts_reporting[m.key] ?? 0}/{data!.tracked_posts} posts reporting</p>
              </div>
            ))}
          </div>

          <Card title="Trend" actions={
            <Select value={metric} onChange={(e) => setMetric(e.target.value as keyof MetricsSnapshot)} className="h-7 w-44 py-0 text-xs">
              {METRICS.map((m) => <option key={m.key} value={m.key}>{m.label}</option>)}
            </Select>}>
            <TrendChart posts={posts} metric={metric} />
          </Card>

          <Card title="Per post" padded={false}>
            <div className="overflow-x-auto">
              <table className="w-full text-sm">
                <thead className="border-b border-line text-left text-xs text-muted">
                  <tr>
                    <th className="px-4 py-2 font-medium">Post</th>
                    {METRICS.map((m) => <th key={m.key} className="px-2 py-2 text-right font-medium">{m.label}</th>)}
                    <th className="px-4 py-2 text-right font-medium">Updated</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-line">
                  {posts.map((p) => (
                    <tr key={p.id}>
                      <td className="max-w-64 px-4 py-2.5">
                        <p className="truncate text-zinc-100">{p.post_title}</p>
                        <p className="text-xs text-muted">{p.status} · {formatDate(p.published_at ?? p.scheduled_for)}</p>
                        {p.latest_metrics?.errors && <p className="text-xs text-amber-400" title={JSON.stringify(p.latest_metrics.errors)}>Some metrics unavailable from API</p>}
                      </td>
                      {METRICS.map((m) => <td key={m.key} className="px-2 py-2.5 text-right tabular-nums">{show(p.latest_metrics?.[m.key] as number | null, m.fmt)}</td>)}
                      <td className="px-4 py-2.5 text-right text-xs text-muted">
                        <div className="flex items-center justify-end gap-1">
                          {p.latest_metrics ? timeAgo(p.latest_metrics.collected_at) : "never"}
                          <Button size="sm" variant="ghost" onClick={() => refresh.mutate(p.id)}><RefreshCw className="size-3" /></Button>
                          {p.permalink && <a href={p.permalink} target="_blank" rel="noreferrer"><Button size="sm" variant="ghost"><ExternalLink className="size-3" /></Button></a>}
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </Card>
        </>
      )}
    </div>
  );
}

const COLORS = ["#4f8cff", "#34d399", "#f59e0b", "#f472b6", "#a78bfa", "#22d3ee", "#f87171", "#a3e635"];

function TrendChart({ posts, metric }: { posts: Publication[]; metric: keyof MetricsSnapshot }) {
  const series = posts
    .map((p) => ({ p, pts: (p.history ?? []).filter((h) => typeof h[metric] === "number")
      .map((h) => ({ t: new Date(h.collected_at).getTime(), v: h[metric] as number })) }))
    .filter((s) => s.pts.length > 0)
    .slice(0, COLORS.length);
  if (!series.length) return <p className="py-8 text-center text-sm text-muted">No collected values for this metric yet.</p>;
  const all = series.flatMap((s) => s.pts);
  const [t0, t1] = [Math.min(...all.map((x) => x.t)), Math.max(...all.map((x) => x.t))];
  const vmax = Math.max(1, ...all.map((x) => x.v));
  const W = 900, H = 220, P = 32;
  const x = (t: number) => P + ((t - t0) / Math.max(1, t1 - t0)) * (W - 2 * P);
  const y = (v: number) => H - P - (v / vmax) * (H - 2 * P);
  return (
    <div>
      <svg viewBox={`0 0 ${W} ${H}`} className="w-full">
        {[0, 0.5, 1].map((f) => (
          <g key={f}>
            <line x1={P} x2={W - P} y1={y(vmax * f)} y2={y(vmax * f)} stroke="#2a2b30" />
            <text x={4} y={y(vmax * f) + 4} fill="#8b8d94" fontSize="11">{formatNumber(Math.round(vmax * f))}</text>
          </g>
        ))}
        {series.map((s, i) => (
          <g key={s.p.id}>
            <polyline fill="none" stroke={COLORS[i]} strokeWidth={2} points={s.pts.map((pt) => `${x(pt.t)},${y(pt.v)}`).join(" ")} />
            {s.pts.map((pt) => <circle key={pt.t} cx={x(pt.t)} cy={y(pt.v)} r={3} fill={COLORS[i]} />)}
          </g>
        ))}
      </svg>
      <div className="mt-2 flex flex-wrap gap-3 text-xs">
        {series.map((s, i) => (
          <span key={s.p.id} className="flex items-center gap-1.5 text-muted">
            <span className={cx("size-2 rounded-full")} style={{ background: COLORS[i] }} />{s.p.post_title}
          </span>
        ))}
      </div>
    </div>
  );
}
