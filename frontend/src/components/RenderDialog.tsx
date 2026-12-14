import { useState } from "react";
import { api } from "../lib/api";
import { useAction, useMusic, useProfile, useTemplates } from "../lib/hooks";
import type { VideoSummary } from "../lib/types";
import { Button, Checkbox, Input, Modal, Select } from "./ui";

type Mode = "default" | "track" | "rotate" | "none";

/** Batch render options: template, duration, and how music is assigned across the batch. */
export function RenderDialog({ postIds, open, onClose, onDone }:
  { postIds: number[]; open: boolean; onClose: () => void; onDone?: () => void }) {
  const { data: music = [] } = useMusic();
  const { data: templates = [] } = useTemplates();
  const { data: profile } = useProfile();
  const [mode, setMode] = useState<Mode>("default");
  const [tracks, setTracks] = useState<number[]>([]);
  const [templateId, setTemplateId] = useState<string>("");
  const [duration, setDuration] = useState<string>("");

  const render = useAction(
    () => api.post<{ videos: VideoSummary[] }>("/api/videos/render", {
      post_ids: postIds, music_mode: mode,
      music_track_ids: mode === "track" ? tracks.slice(0, 1) : tracks,
      template_id: templateId ? Number(templateId) : undefined,
      duration_seconds: duration ? Number(duration) : undefined,
    }),
    { invalidate: ["posts", "videos"], success: (r) => `Queued ${r.videos.length} render${r.videos.length === 1 ? "" : "s"}`,
      onSuccess: () => { onClose(); onDone?.(); } },
  );

  const defaultMusic = music.find((m) => m.id === profile?.default_music_id);
  const needsTracks = (mode === "track" || mode === "rotate") && tracks.length === 0;

  return (
    <Modal open={open} onClose={onClose} title={`Render ${postIds.length} video${postIds.length === 1 ? "" : "s"}`}>
      <div className="space-y-4">
        <Select label="Background music" value={mode} onChange={(e) => setMode(e.target.value as Mode)}>
          <option value="default">Post / page default{defaultMusic ? ` (${defaultMusic.name})` : " (none set: silent)"}</option>
          <option value="track">One track for every video</option>
          <option value="rotate">Rotate through selected tracks</option>
          <option value="none">No music (silent audio track)</option>
        </Select>
        {(mode === "track" || mode === "rotate") && (
          <div className="max-h-48 space-y-2 overflow-auto rounded-md border border-line p-3">
            {music.length === 0 && <p className="text-sm text-muted">Upload tracks in the Music Library first.</p>}
            {music.map((m) => (
              <Checkbox key={m.id} label={m.name} checked={tracks.includes(m.id)}
                onChange={(v) => setTracks(mode === "track" ? (v ? [m.id] : []) : v ? [...tracks, m.id] : tracks.filter((t) => t !== m.id))} />
            ))}
          </div>
        )}
        <div className="grid grid-cols-2 gap-3">
          <Select label="Template" value={templateId} onChange={(e) => setTemplateId(e.target.value)}>
            <option value="">Post / page default</option>
            {templates.map((t) => <option key={t.id} value={t.id}>{t.name}</option>)}
          </Select>
          <Input label="Duration (seconds)" type="number" min={3} max={600} step={1}
            placeholder={`Default: ${profile?.default_duration_seconds ?? 15}`} value={duration}
            onChange={(e) => setDuration(e.target.value)} />
        </div>
        <div className="flex justify-end gap-2 pt-2">
          <Button variant="ghost" onClick={onClose}>Cancel</Button>
          <Button variant="primary" disabled={needsTracks || !postIds.length} loading={render.isPending}
            onClick={() => render.mutate(undefined)}>Render</Button>
        </div>
      </div>
    </Modal>
  );
}
