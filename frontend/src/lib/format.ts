export function formatBytes(n: number | null | undefined): string {
  if (n == null) return "—";
  const units = ["B", "KB", "MB", "GB"];
  let i = 0;
  let v = n;
  while (v >= 1024 && i < units.length - 1) {
    v /= 1024;
    i++;
  }
  return `${v.toFixed(i === 0 ? 0 : 1)} ${units[i]}`;
}

export function formatDuration(seconds: number | null | undefined): string {
  if (seconds == null) return "—";
  const s = Math.round(seconds);
  const m = Math.floor(s / 60);
  return m ? `${m}:${String(s % 60).padStart(2, "0")}` : `${s}s`;
}

export function formatNumber(n: number | null | undefined): string {
  if (n == null) return "—";
  return new Intl.NumberFormat(undefined, { notation: n >= 10000 ? "compact" : "standard" }).format(n);
}

export function timeAgo(iso: string | null | undefined, now: Date = new Date()): string {
  if (!iso) return "—";
  const diff = (now.getTime() - new Date(iso).getTime()) / 1000;
  const future = diff < 0;
  const a = Math.abs(diff);
  const [v, u] =
    a < 60 ? [Math.round(a), "s"] : a < 3600 ? [Math.round(a / 60), "m"] : a < 86400 ? [Math.round(a / 3600), "h"] : [Math.round(a / 86400), "d"];
  return future ? `in ${v}${u}` : `${v}${u} ago`;
}

export function formatDate(iso: string | null | undefined): string {
  if (!iso) return "—";
  return new Date(iso).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
}

export const STAGE_LABELS: Record<string, string> = {
  content_review: "Content review",
  content_rejected: "Rejected",
  ready_to_render: "Ready to render",
  rendering: "Rendering",
  render_failed: "Render failed",
  video_review: "Video review",
  video_rejected: "Video rejected",
  ready_to_publish: "Ready to publish",
  publishing: "Publishing",
  scheduled: "Scheduled",
  published: "Published",
  publish_failed: "Publish failed",
};

export const JOB_LABELS: Record<string, string> = {
  analyze_style: "Style analysis",
  generate_posts: "Content generation",
  render_video: "Video render",
  publish_video: "Facebook publish",
  collect_analytics: "Analytics refresh",
};

/** Convert a local datetime-input value ("2026-01-01T10:00") to an ISO string with timezone. */
export function localInputToIso(value: string): string {
  return new Date(value).toISOString();
}
