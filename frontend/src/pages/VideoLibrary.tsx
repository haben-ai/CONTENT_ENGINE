import { useQuery } from "@tanstack/react-query";
import { Film, Pencil } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router-dom";
import { Badge, Button, Card, cx, Empty, Modal, PageHeader, StatusBadge } from "../components/ui";
import { VideoPanel } from "../components/VideoCard";
import { api } from "../lib/api";
import { formatDuration, timeAgo } from "../lib/format";
import type { Video } from "../lib/types";

type Filter = "review" | "approved" | "failed" | "rendering" | "all";
const FILTERS: Record<Filter, { label: string; query: string }> = {
  review: { label: "Awaiting approval", query: "status=rendered&approval_status=pending" },
  approved: { label: "Approved", query: "approval_status=approved" },
  rendering: { label: "Rendering", query: "status=pending,rendering" },
  failed: { label: "Failed", query: "status=failed" },
  all: { label: "All", query: "" },
};

export default function VideoLibrary() {
  const [filter, setFilter] = useState<Filter>("review");
  const [openId, setOpenId] = useState<number | null>(null);
  const { data: videos = [], isLoading } = useQuery({
    queryKey: ["videos", filter],
    queryFn: () => api.get<Video[]>(`/api/videos?${FILTERS[filter].query}`),
    refetchInterval: (q) => (q.state.data?.some((v) => v.status === "pending" || v.status === "rendering") ? 2000 : false),
  });
  const open = videos.find((v) => v.id === openId);

  return (
    <div>
      <PageHeader title="Video Library" description="Preview, approve, download or re-render videos. Nothing is published without your approval."
        actions={<div className="flex rounded-md border border-line p-0.5">
          {(Object.keys(FILTERS) as Filter[]).map((f) => (
            <button key={f} onClick={() => setFilter(f)}
              className={cx("rounded px-2.5 py-1 text-xs", filter === f ? "bg-panel-2 text-zinc-100" : "text-muted hover:text-zinc-300")}>
              {FILTERS[f].label}
            </button>
          ))}
        </div>} />
      {!isLoading && videos.length === 0 && <Empty icon={<Film className="size-6" />} title="No videos in this view">Approve posts in the Content Studio and render them.</Empty>}
      <div className="grid grid-cols-2 gap-4 md:grid-cols-3 xl:grid-cols-5 2xl:grid-cols-6">
        {videos.map((v) => (
          <button key={v.id} onClick={() => setOpenId(v.id)} className="group overflow-hidden rounded-lg border border-line bg-panel text-left hover:border-zinc-600">
            <div className="relative aspect-[9/16] bg-black">
              {v.thumbnail_url ? <img src={v.thumbnail_url} alt="" className="h-full w-full object-cover" />
                : <div className="flex h-full items-center justify-center text-xs text-muted">{v.status === "failed" ? "Render failed" : `Rendering ${v.progress}%`}</div>}
              <div className="absolute left-2 top-2 flex flex-col items-start gap-1">
                <StatusBadge status={v.status} />
                {v.status === "rendered" && <StatusBadge status={v.approval_status} />}
              </div>
            </div>
            <div className="space-y-1 p-2.5">
              <p className="truncate text-sm font-medium text-zinc-100">{v.post.title}</p>
              <p className="line-clamp-2 text-xs text-muted">{v.post.paragraphs[0]}</p>
              <div className="flex flex-wrap gap-1 pt-1">
                {v.post.category && <Badge>{v.post.category}</Badge>}
                <Badge>{formatDuration(v.duration_seconds)}</Badge>
                <Badge>{v.music_name ? `♪ ${v.music_name}` : "no music"}</Badge>
              </div>
            </div>
          </button>
        ))}
      </div>

      <Modal open={!!open} onClose={() => setOpenId(null)} title={open?.post.title ?? ""} wide>
        {open && (
          <div className="grid grid-cols-1 gap-6 md:grid-cols-[minmax(0,1fr)_minmax(0,1fr)]">
            <VideoPanel video={open} />
            <Card title="Post" actions={<Link to="/studio"><Button size="sm" variant="ghost"><Pencil className="size-3.5" />Edit in Studio</Button></Link>}>
              <div className="space-y-3 text-sm">
                {open.post.paragraphs.map((p, i) => <p key={i} className="text-zinc-200">{p}</p>)}
                <div className="border-t border-line pt-3">
                  <p className="text-xs font-medium text-zinc-400">Facebook caption</p>
                  <p className="mt-1 text-zinc-300">{open.post.facebook_caption}</p>
                  <p className="mt-1 text-xs text-accent">{open.post.hashtags.map((h) => `#${h}`).join(" ")}</p>
                </div>
                <p className="text-xs text-muted">Rendered {timeAgo(open.rendered_at)} · {open.width}×{open.height} · {open.fps} fps</p>
              </div>
            </Card>
          </div>
        )}
      </Modal>
    </div>
  );
}
