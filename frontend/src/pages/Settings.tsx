import { Upload } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { PostPreview } from "../components/PostPreview";
import { Button, Card, Checkbox, Input, PageHeader, Select } from "../components/ui";
import { api } from "../lib/api";
import { formatBytes } from "../lib/format";
import { useAction, useMusic, useProfile, useSystemStatus, useTemplates } from "../lib/hooks";
import type { Profile } from "../lib/types";

const RESOLUTIONS = [
  { label: "1080 × 1920 (9:16, recommended)", w: 1080, h: 1920 },
  { label: "720 × 1280 (9:16)", w: 720, h: 1280 },
  { label: "1080 × 1350 (4:5)", w: 1080, h: 1350 },
  { label: "1080 × 1080 (1:1)", w: 1080, h: 1080 },
];

type Form = Omit<Profile, "id" | "profile_image_url" | "badge_will_render" | "verified_attested_at" | "last_generation_params">;

export default function SettingsPage() {
  const { data: profile } = useProfile();
  const { data: music = [] } = useMusic();
  const { data: templates = [] } = useTemplates();
  const { data: system } = useSystemStatus();
  const [f, setF] = useState<Form | null>(null);
  const [attest, setAttest] = useState(false);
  const [previewKey, setPreviewKey] = useState(0);
  const fileRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    if (profile) {
      const { id: _id, profile_image_url: _u, badge_will_render: _b, verified_attested_at, last_generation_params: _l, ...rest } = profile;
      setF(rest);
      setAttest(Boolean(verified_attested_at));
    }
  }, [profile]);

  const save = useAction(() => {
    const clear = (["background_color", "text_color", "username_color", "font_family", "font_size", "text_alignment",
      "default_music_id", "default_template_id"] as const).filter((k) => f![k] === null || f![k] === "");
    const body: Record<string, unknown> = { ...f, verified_attestation: f!.show_verified_badge ? attest : false, clear_fields: clear };
    for (const k of clear) delete body[k];
    return api.put<Profile>("/api/profile", body);
  }, { invalidate: ["profile"], success: "Page profile saved", onSuccess: () => setPreviewKey((k) => k + 1) });
  const avatar = useAction((file: File) => { const form = new FormData(); form.append("file", file); return api.upload<Profile>("/api/profile/avatar", form); },
    { invalidate: ["profile"], success: "Profile picture updated", onSuccess: () => setPreviewKey((k) => k + 1) });
  const cleanup = useAction((dry: boolean) => api.post<{ items: number; bytes: number; dry_run: boolean }>(`/api/system/cleanup?dry_run=${dry}`),
    { success: (r) => r.dry_run ? `${r.items} unused item(s), ${formatBytes(r.bytes)} could be freed` : `Removed ${r.items} item(s), freed ${formatBytes(r.bytes)}` });

  if (!f || !profile) return null;
  const set = <K extends keyof Form>(k: K, v: Form[K]) => setF({ ...f, [k]: v });
  const color = (k: "background_color" | "text_color" | "username_color", label: string) => (
    <label className="block">
      <span className="mb-1 flex justify-between text-xs font-medium text-zinc-400">{label}
        {f[k] && <button className="font-normal text-muted hover:text-zinc-200" onClick={() => set(k, null)}>use template</button>}</span>
      <div className="flex items-center gap-2">
        <input type="color" value={f[k] ?? "#000000"} onChange={(e) => set(k, e.target.value.toUpperCase())} className="h-8 w-10 rounded border border-line bg-transparent" />
        <span className="font-mono text-xs text-muted">{f[k] ?? "template value"}</span>
      </div>
    </label>
  );

  return (
    <div className="space-y-6">
      <PageHeader title="Settings" description="Your page identity and production defaults, saved as a reusable page profile."
        actions={<Button variant="primary" loading={save.isPending} onClick={() => save.mutate(undefined)}>Save settings</Button>} />
      <div className="grid grid-cols-1 gap-5 xl:grid-cols-[minmax(0,1fr)_auto]">
        <div className="space-y-5">
          <Card title="Page identity">
            <div className="grid grid-cols-1 gap-4 md:grid-cols-[auto_1fr_1fr]">
              <div className="flex flex-col items-center gap-2">
                {profile.profile_image_url ? <img src={profile.profile_image_url} className="size-20 rounded-full object-cover" alt="" />
                  : <div className="flex size-20 items-center justify-center rounded-full bg-zinc-800 text-2xl font-bold">{f.page_name[0]}</div>}
                <input ref={fileRef} type="file" accept="image/png,image/jpeg,image/webp" hidden onChange={(e) => { const x = e.target.files?.[0]; if (x) avatar.mutate(x); e.target.value = ""; }} />
                <Button size="sm" loading={avatar.isPending} onClick={() => fileRef.current?.click()}><Upload className="size-3.5" />Picture</Button>
              </div>
              <Input label="Page name" value={f.page_name} onChange={(e) => set("page_name", e.target.value)} />
              <Input label="Username" value={f.username} onChange={(e) => set("username", e.target.value)} />
            </div>
            <div className="mt-4 space-y-2 rounded-md border border-line p-3">
              <Checkbox label="Show verification badge" checked={f.show_verified_badge} onChange={(v) => set("show_verified_badge", v)}
                description="Only for pages that Meta has actually verified. Showing a badge on an unverified page misleads viewers and can break Facebook's rules." />
              {f.show_verified_badge && (
                <Checkbox label="I confirm this Facebook Page is verified by Meta" checked={attest} onChange={setAttest} />
              )}
            </div>
          </Card>

          <Card title="Brand overrides" actions={<span className="text-xs text-muted">Unset values use the template</span>}>
            <div className="grid grid-cols-2 gap-4 md:grid-cols-3">
              {color("background_color", "Background")}
              {color("text_color", "Text")}
              {color("username_color", "Username")}
              <Input label="Font family (CSS)" placeholder="template value" value={f.font_family ?? ""} onChange={(e) => set("font_family", e.target.value || null)} />
              <Input label="Max font size (px)" type="number" min={16} max={160} placeholder="template value" value={f.font_size ?? ""}
                onChange={(e) => set("font_size", e.target.value ? Number(e.target.value) : null)} />
              <Select label="Text alignment" value={f.text_alignment ?? ""} onChange={(e) => set("text_alignment", e.target.value || null)}>
                <option value="">Template value</option>
                {["left", "center", "right", "justify"].map((a) => <option key={a}>{a}</option>)}
              </Select>
            </div>
          </Card>

          <Card title="Production defaults">
            <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
              <Input label="Default video duration (s)" type="number" min={3} max={600} value={f.default_duration_seconds}
                onChange={(e) => set("default_duration_seconds", Number(e.target.value))} />
              <Select label="Resolution" value={`${f.video_width}x${f.video_height}`} onChange={(e) => {
                const r = RESOLUTIONS.find((x) => `${x.w}x${x.h}` === e.target.value)!;
                setF({ ...f, video_width: r.w, video_height: r.h });
              }}>
                {RESOLUTIONS.map((r) => <option key={r.label} value={`${r.w}x${r.h}`}>{r.label}</option>)}
              </Select>
              <Select label="Default background music" value={f.default_music_id ?? ""} onChange={(e) => set("default_music_id", e.target.value ? Number(e.target.value) : null)}>
                <option value="">None (silent)</option>
                {music.map((m) => <option key={m.id} value={m.id}>{m.name}</option>)}
              </Select>
              <Select label="Default template" value={f.default_template_id ?? ""} onChange={(e) => set("default_template_id", e.target.value ? Number(e.target.value) : null)}>
                <option value="">Global default</option>
                {templates.map((t) => <option key={t.id} value={t.id}>{t.name}</option>)}
              </Select>
            </div>
            <div className="mt-4 space-y-3">
              <Checkbox label="Render automatically when a post is approved" checked={f.auto_render_on_approval} onChange={(v) => set("auto_render_on_approval", v)}
                description="Uses the default music, template and duration." />
              <Checkbox label="Publish automatically after a successful render" checked={f.auto_publish} onChange={(v) => set("auto_publish", v)}
                description="Skips manual video approval and posts as a Reel to the active Facebook Page as soon as quality checks pass. Leave off to review every video first." />
            </div>
          </Card>

          <Card title="System">
            <dl className="grid grid-cols-2 gap-x-6 gap-y-2 text-sm md:grid-cols-3">
              <dt className="text-muted">Claude model</dt><dd className="md:col-span-2">{system?.claude.configured ? `${system.claude.model} (effort ${system.claude.effort})` : "Not connected: run `ant auth login` or set ANTHROPIC_API_KEY"}</dd>
              <dt className="text-muted">Meta Graph API</dt><dd className="md:col-span-2">{system?.meta.oauth_configured ? `App configured · ${system.meta.graph_version}` : "App not configured (manual export only)"}</dd>
              <dt className="text-muted">FFmpeg / ffprobe</dt><dd className="md:col-span-2">{system?.ffmpeg && system.ffprobe ? "Available" : "Missing"}</dd>
              <dt className="text-muted">Database</dt><dd className="md:col-span-2">{system?.database}</dd>
            </dl>
            <div className="mt-4 flex gap-2">
              <Button size="sm" loading={cleanup.isPending} onClick={() => cleanup.mutate(true)}>Check unused files</Button>
              <Button size="sm" variant="danger" onClick={() => confirm("Delete orphaned renders and files of rejected videos?") && cleanup.mutate(false)}>Clean up</Button>
            </div>
          </Card>
        </div>
        <div className="xl:sticky xl:top-0 xl:self-start">
          <p className="mb-2 text-xs text-muted">Preview (saved settings)</p>
          <PostPreview refreshKey={previewKey} width={profile.video_width} height={profile.video_height} displayWidth={280} />
        </div>
      </div>
    </div>
  );
}
