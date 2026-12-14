import { AlertTriangle, Check, Download, RotateCw, X } from "lucide-react";
import { useState } from "react";
import { api } from "../lib/api";
import { formatBytes, formatDuration } from "../lib/format";
import { useAction, useMusic } from "../lib/hooks";
import type { VideoSummary } from "../lib/types";
import { Badge, Button, Input, Modal, ProgressBar, Select, StatusBadge } from "./ui";

/** Player + review controls for one rendered video. Used by the Studio and Video Library. */
export function VideoPanel({ video, compact }: { video: VideoSummary; compact?: boolean }) {
  const { data: music = [] } = useMusic();
  const [rerenderOpen, setRerenderOpen] = useState(false);
  const inv = ["videos", "posts"];
  const approve = useAction(() => api.post(`/api/videos/${video.id}/approve`), { invalidate: inv, success: "Video approved" });
  const reject = useAction(() => api.post(`/api/videos/${video.id}/reject`), { invalidate: inv, success: "Video rejected" });
  const busy = video.status === "pending" || video.status === "rendering";
  const published = video.publications.length > 0;

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-2">
        <StatusBadge status={video.status} />
        {video.status === "rendered" && <StatusBadge status={video.approval_status} label={`video ${video.approval_status}`} />}
        {video.music_name ? <Badge>♪ {video.music_name}</Badge> : video.status === "rendered" && <Badge>no music</Badge>}
        <Badge>{formatDuration(video.duration_seconds)}</Badge>
        {video.file_size_bytes != null && <Badge>{formatBytes(video.file_size_bytes)}</Badge>}
      </div>

      {busy && <div className="space-y-1"><ProgressBar value={video.progress} /><p className="text-xs text-muted">Rendering… {video.progress}%</p></div>}

      {video.status === "failed" && (
        <div className="flex gap-2 rounded-md border border-red-500/30 bg-red-500/5 p-3 text-xs text-red-300">
          <AlertTriangle className="mt-0.5 size-3.5 shrink-0" /><span className="break-words">{video.error}</span>
        </div>
      )}

      {video.video_url && video.status !== "pending" && video.status !== "rendering" && (
        <video key={video.video_url} src={video.video_url} poster={video.thumbnail_url ?? undefined} controls preload="none"
          className={compact ? "w-full max-w-[260px] rounded-md border border-line" : "w-full max-w-[320px] rounded-md border border-line"} />
      )}

      {video.qc_report && (
        <details className="text-xs text-muted">
          <summary className="cursor-pointer select-none">
            Quality checks: {video.qc_report.passed ? <span className="text-emerald-400">passed</span> : <span className="text-red-400">failed</span>}
            {video.qc_report.warnings.length > 0 && <span className="text-amber-400"> · {video.qc_report.warnings.length} warning(s)</span>}
          </summary>
          <ul className="mt-2 space-y-0.5">
            {video.qc_report.checks.map((c) => (
              <li key={c.name} className="flex gap-2">
                <span className={c.passed ? "text-emerald-400" : "text-red-400"}>{c.passed ? "✓" : "✗"}</span>
                <span>{c.name.replace(/_/g, " ")}</span><span className="text-zinc-600">{c.detail}</span>
              </li>
            ))}
            {video.qc_report.warnings.map((w) => <li key={w} className="text-amber-400">! {w}</li>)}
          </ul>
        </details>
      )}

      <div className="flex flex-wrap gap-2">
        {video.status === "rendered" && video.approval_status !== "approved" && (
          <Button size="sm" variant="primary" loading={approve.isPending} onClick={() => approve.mutate(undefined)}><Check className="size-3.5" />Approve video</Button>
        )}
        {video.status === "rendered" && video.approval_status !== "rejected" && !published && (
          <Button size="sm" variant="danger" loading={reject.isPending} onClick={() => reject.mutate(undefined)}><X className="size-3.5" />Reject</Button>
        )}
        {video.video_url && (
          <a href={`/api/videos/${video.id}/download`} download>
            <Button size="sm"><Download className="size-3.5" />MP4</Button>
          </a>
        )}
        {!busy && !published && (
          <Button size="sm" variant="ghost" onClick={() => setRerenderOpen(true)}><RotateCw className="size-3.5" />{video.status === "failed" ? "Retry render" : "Re-render"}</Button>
        )}
      </div>
      <RerenderDialog video={video} music={music} open={rerenderOpen} onClose={() => setRerenderOpen(false)} />
    </div>
  );
}

function RerenderDialog({ video, music, open, onClose }:
  { video: VideoSummary; music: { id: number; name: string }[]; open: boolean; onClose: () => void }) {
  const [musicId, setMusicId] = useState<string>(video.music_track_id ? String(video.music_track_id) : "none");
  const [duration, setDuration] = useState(String(video.duration_seconds));
  const [volume, setVolume] = useState(video.audio_volume != null ? String(video.audio_volume) : "");
  const [fadeIn, setFadeIn] = useState(video.fade_in_seconds != null ? String(video.fade_in_seconds) : "");
  const [fadeOut, setFadeOut] = useState(video.fade_out_seconds != null ? String(video.fade_out_seconds) : "");
  const num = (v: string) => (v === "" ? undefined : Number(v));
  const go = useAction(
    () => api.post(`/api/videos/${video.id}/rerender`, {
      music_track_id: musicId !== "none" ? Number(musicId) : undefined, no_music: musicId === "none",
      duration_seconds: num(duration), volume: num(volume), fade_in_seconds: num(fadeIn), fade_out_seconds: num(fadeOut),
    }),
    { invalidate: ["videos", "posts"], success: "Re-render queued (text is not regenerated)", onSuccess: onClose },
  );
  return (
    <Modal open={open} onClose={onClose} title="Re-render video">
      <div className="space-y-3">
        <p className="text-xs text-muted">Uses the post's current approved text and the selected settings. The video must be approved again afterwards.</p>
        <Select label="Music" value={musicId} onChange={(e) => setMusicId(e.target.value)}>
          <option value="none">No music</option>
          {music.map((m) => <option key={m.id} value={m.id}>{m.name}</option>)}
        </Select>
        <div className="grid grid-cols-2 gap-3">
          <Input label="Duration (s)" type="number" min={3} max={600} value={duration} onChange={(e) => setDuration(e.target.value)} />
          <Input label="Volume (0–2)" hint="blank = track default" type="number" min={0} max={2} step={0.05} value={volume} onChange={(e) => setVolume(e.target.value)} />
          <Input label="Fade in (s)" hint="blank = track default" type="number" min={0} max={30} step={0.1} value={fadeIn} onChange={(e) => setFadeIn(e.target.value)} />
          <Input label="Fade out (s)" hint="blank = track default" type="number" min={0} max={30} step={0.1} value={fadeOut} onChange={(e) => setFadeOut(e.target.value)} />
        </div>
        <div className="flex justify-end gap-2 pt-2">
          <Button variant="ghost" onClick={onClose}>Cancel</Button>
          <Button variant="primary" loading={go.isPending} onClick={() => go.mutate(undefined)}>Re-render</Button>
        </div>
      </div>
    </Modal>
  );
}
