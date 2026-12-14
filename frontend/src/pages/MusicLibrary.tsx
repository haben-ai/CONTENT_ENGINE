import { Music2, Star, Trash2, Upload } from "lucide-react";
import { useState } from "react";
import { Badge, Button, Card, Checkbox, Empty, Input, Modal, PageHeader } from "../components/ui";
import { api } from "../lib/api";
import { formatDuration } from "../lib/format";
import { useAction, useMusic, useProfile } from "../lib/hooks";
import type { MusicTrack } from "../lib/types";

export default function MusicLibrary() {
  const { data: tracks = [] } = useMusic();
  const { data: profile } = useProfile();
  const [uploadOpen, setUploadOpen] = useState(false);

  return (
    <div>
      <PageHeader title="Music Library"
        description="Background tracks for your videos. Only upload music you own or are licensed to use on Facebook."
        actions={<Button variant="primary" onClick={() => setUploadOpen(true)}><Upload className="size-4" />Upload track</Button>} />
      {tracks.length === 0 ? (
        <Empty icon={<Music2 className="size-6" />} title="No music yet">Upload MP3 or WAV files. Videos without music get a silent audio track.</Empty>
      ) : (
        <div className="space-y-3">
          {tracks.map((t) => <TrackRow key={t.id} track={t} isDefault={profile?.default_music_id === t.id} />)}
        </div>
      )}
      <UploadDialog open={uploadOpen} onClose={() => setUploadOpen(false)} />
    </div>
  );
}

function TrackRow({ track, isDefault }: { track: MusicTrack; isDefault: boolean }) {
  const [v, setV] = useState({ volume: track.volume, fade_in_seconds: track.fade_in_seconds,
    fade_out_seconds: track.fade_out_seconds, start_offset_seconds: track.start_offset_seconds, name: track.name });
  const dirty = JSON.stringify(v) !== JSON.stringify({ volume: track.volume, fade_in_seconds: track.fade_in_seconds,
    fade_out_seconds: track.fade_out_seconds, start_offset_seconds: track.start_offset_seconds, name: track.name });
  const save = useAction(() => api.put(`/api/music/${track.id}`, v), { invalidate: ["music"], success: "Track settings saved" });
  const setDefault = useAction(() => api.put("/api/profile", isDefault ? { clear_fields: ["default_music_id"] } : { default_music_id: track.id }),
    { invalidate: ["profile"], success: isDefault ? "Default music cleared" : `“${track.name}” is now the default` });
  const del = useAction(() => api.del(`/api/music/${track.id}`), { invalidate: ["music", "profile"], success: "Track deleted" });
  const n = (k: keyof typeof v) => (e: React.ChangeEvent<HTMLInputElement>) => setV({ ...v, [k]: Number(e.target.value) });

  return (
    <Card>
      <div className="flex flex-wrap items-center gap-4">
        <div className="min-w-56 flex-1">
          <div className="flex items-center gap-2">
            <Input value={v.name} onChange={(e) => setV({ ...v, name: e.target.value })} className="max-w-xs font-medium" />
            {isDefault && <Badge tone="blue">default</Badge>}
          </div>
          <p className="mt-1 text-xs text-muted">{track.original_filename} · {formatDuration(track.duration_seconds)}{track.license_note ? ` · ${track.license_note}` : ""}</p>
        </div>
        <audio src={track.url} controls preload="none" className="h-9" />
      </div>
      <div className="mt-3 flex flex-wrap items-end gap-3">
        <Input label="Volume (0–2)" type="number" min={0} max={2} step={0.05} value={v.volume} onChange={n("volume")} className="w-28" />
        <Input label="Fade in (s)" type="number" min={0} max={30} step={0.1} value={v.fade_in_seconds} onChange={n("fade_in_seconds")} className="w-28" />
        <Input label="Fade out (s)" type="number" min={0} max={30} step={0.1} value={v.fade_out_seconds} onChange={n("fade_out_seconds")} className="w-28" />
        <Input label="Start at (s)" type="number" min={0} step={0.5} value={v.start_offset_seconds} onChange={n("start_offset_seconds")} className="w-28" />
        <Button variant={dirty ? "primary" : "secondary"} disabled={!dirty} loading={save.isPending} onClick={() => save.mutate(undefined)}>Save</Button>
        <Button variant="ghost" loading={setDefault.isPending} onClick={() => setDefault.mutate(undefined)}>
          <Star className="size-4" />{isDefault ? "Unset default" : "Set as default"}
        </Button>
        <Button variant="danger" className="ml-auto" onClick={() => confirm(`Delete “${track.name}”? Already rendered videos are not affected.`) && del.mutate(undefined)}>
          <Trash2 className="size-4" />
        </Button>
      </div>
    </Card>
  );
}

function UploadDialog({ open, onClose }: { open: boolean; onClose: () => void }) {
  const [file, setFile] = useState<File | null>(null);
  const [name, setName] = useState("");
  const [license, setLicense] = useState("");
  const [rights, setRights] = useState(false);
  const upload = useAction(() => {
    const form = new FormData();
    form.append("file", file!);
    form.append("name", name);
    form.append("license_note", license);
    form.append("rights_confirmed", String(rights));
    return api.upload("/api/music", form);
  }, { invalidate: ["music"], success: "Track uploaded", onSuccess: () => { onClose(); setFile(null); setName(""); setLicense(""); setRights(false); } });

  return (
    <Modal open={open} onClose={onClose} title="Upload music">
      <div className="space-y-3">
        <input type="file" accept=".mp3,.wav,audio/mpeg,audio/wav" onChange={(e) => setFile(e.target.files?.[0] ?? null)}
          className="block w-full text-sm text-muted file:mr-3 file:rounded-md file:border file:border-line file:bg-panel-2 file:px-3 file:py-1.5 file:text-sm file:text-zinc-200" />
        <Input label="Name" hint="optional" value={name} onChange={(e) => setName(e.target.value)} />
        <Input label="Licence / source note" hint="optional" placeholder="e.g. Purchased from … licence #123" value={license} onChange={(e) => setLicense(e.target.value)} />
        <Checkbox checked={rights} onChange={setRights} label="I own this music or have permission to use it in published videos"
          description="Required. Facebook may mute or remove videos that use unlicensed music." />
        <div className="flex justify-end gap-2 pt-2">
          <Button variant="ghost" onClick={onClose}>Cancel</Button>
          <Button variant="primary" disabled={!file || !rights} loading={upload.isPending} onClick={() => upload.mutate(undefined)}>Upload</Button>
        </div>
      </div>
    </Modal>
  );
}
