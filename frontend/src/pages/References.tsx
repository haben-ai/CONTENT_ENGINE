import { useQuery } from "@tanstack/react-query";
import { ImagePlus, ScanSearch, Trash2, Upload } from "lucide-react";
import { useRef, useState } from "react";
import { Badge, Button, Card, cx, Empty, Input, PageHeader, Select } from "../components/ui";
import { api } from "../lib/api";
import { formatDate } from "../lib/format";
import { useAction, useProfile, useSystemStatus, useTemplates } from "../lib/hooks";
import type { Job, Screenshot, StyleProfile } from "../lib/types";

// Editable properties. Only these keys are shown as form fields; the rest is read-only context.
const FIELDS: { key: string; label: string; type: "color" | "number" | "text" | "select"; options?: string[]; step?: number }[] = [
  { key: "background", label: "Background", type: "color" },
  { key: "text_color", label: "Text colour", type: "color" },
  { key: "page_name_color", label: "Page name colour", type: "color" },
  { key: "username_color", label: "Username colour", type: "color" },
  { key: "font_family", label: "Font family (CSS)", type: "text" },
  { key: "font_weight", label: "Font weight", type: "select", options: ["light", "regular", "medium", "semibold", "bold"] },
  { key: "text_alignment", label: "Text alignment", type: "select", options: ["left", "center", "right", "justify"] },
  { key: "vertical_position", label: "Vertical position", type: "select", options: ["top", "center"] },
  { key: "font_size", label: "Body font size (px @1080w)", type: "number" },
  { key: "line_height", label: "Line height", type: "number", step: 0.05 },
  { key: "paragraph_spacing", label: "Paragraph spacing (em)", type: "number", step: 0.05 },
  { key: "horizontal_margin", label: "Horizontal margin (px)", type: "number" },
  { key: "top_margin", label: "Header top (px)", type: "number" },
  { key: "header_spacing", label: "Header → text gap (px)", type: "number" },
  { key: "profile_image_size", label: "Profile image (px)", type: "number" },
  { key: "page_name_size", label: "Page name size (px)", type: "number" },
  { key: "username_size", label: "Username size (px)", type: "number" },
];
const WEIGHTS: Record<string, number> = { light: 300, regular: 400, medium: 500, semibold: 600, bold: 700 };

export default function References() {
  const shots = useQuery({ queryKey: ["references"], queryFn: () => api.get<Screenshot[]>("/api/references") });
  const styles = useQuery({ queryKey: ["styles"], queryFn: () => api.get<StyleProfile[]>("/api/styles") });
  const { data: system } = useSystemStatus();
  const [selected, setSelected] = useState<number[]>([]);
  const [name, setName] = useState("");
  const fileRef = useRef<HTMLInputElement>(null);

  const upload = useAction(async (files: FileList) => {
    const form = new FormData();
    for (const f of Array.from(files)) form.append("files", f);
    return api.upload<{ created: Screenshot[]; duplicates: Screenshot[] }>("/api/references", form);
  }, { invalidate: ["references"], success: (r) => `Uploaded ${r.created.length}${r.duplicates.length ? `, ${r.duplicates.length} already in library` : ""}`,
    onSuccess: (r) => setSelected((s) => [...s, ...r.created.map((x) => x.id)]) });
  const remove = useAction((id: number) => api.del(`/api/references/${id}`), { invalidate: ["references"] });
  const analyze = useAction(() => api.post<{ cached: boolean; job: Job | null }>("/api/styles/analyze",
    { screenshot_ids: selected, name: name || undefined }),
  { invalidate: ["styles"], success: (r) => r.cached ? "These screenshots were already analysed: reusing the saved style profile" : "Claude is analysing the screenshots…" });

  return (
    <div className="space-y-6">
      <PageHeader title="Reference Library"
        description="Upload screenshots of posts whose design you want to reproduce. Claude measures the layout once; the resulting style profile is saved and reused."
        actions={<>
          <input ref={fileRef} type="file" accept="image/png,image/jpeg,image/webp" multiple hidden
            onChange={(e) => { if (e.target.files?.length) upload.mutate(e.target.files); e.target.value = ""; }} />
          <Button variant="primary" loading={upload.isPending} onClick={() => fileRef.current?.click()}><Upload className="size-4" />Upload screenshots</Button>
        </>} />

      <Card title="Screenshots" actions={selected.length > 0 && (
        <div className="flex items-center gap-2">
          <Input placeholder="Profile name (optional)" value={name} onChange={(e) => setName(e.target.value)} className="h-7 w-48 py-0 text-xs" />
          <Button size="sm" variant="primary" disabled={!system?.claude.configured || selected.length > 8} loading={analyze.isPending}
            title={selected.length > 8 ? "Select at most 8" : ""} onClick={() => analyze.mutate(undefined)}>
            <ScanSearch className="size-3.5" />Analyse {selected.length} with Claude
          </Button>
        </div>
      )}>
        {(shots.data ?? []).length === 0 ? (
          <Empty icon={<ImagePlus className="size-6" />} title="No reference screenshots yet">
            Upload one or more screenshots of the reference post design (PNG, JPEG or WebP). Without a reference, the default template follows the documented format: black background, circular avatar, bold white name, grey italic username, left-aligned white text.
          </Empty>
        ) : (
          <div className="grid grid-cols-2 gap-3 sm:grid-cols-4 xl:grid-cols-6">
            {shots.data!.map((s) => {
              const on = selected.includes(s.id);
              return (
                <div key={s.id} className={cx("group relative overflow-hidden rounded-md border bg-black", on ? "border-accent ring-1 ring-accent" : "border-line")}>
                  <button className="block w-full" onClick={() => setSelected(on ? selected.filter((x) => x !== s.id) : [...selected, s.id])}>
                    <img src={s.url} alt={s.original_filename} className="aspect-[9/16] w-full object-contain" />
                  </button>
                  <div className="flex items-center justify-between gap-1 border-t border-line bg-panel px-2 py-1">
                    <span className="truncate text-[11px] text-muted">{s.width}×{s.height}</span>
                    <button className="text-zinc-500 hover:text-red-400" onClick={() => remove.mutate(s.id)} aria-label="Delete"><Trash2 className="size-3.5" /></button>
                  </div>
                  {s.style_profile_id && <Badge tone="green" className="absolute left-1.5 top-1.5">analysed</Badge>}
                </div>
              );
            })}
          </div>
        )}
        {!system?.claude.configured && <p className="mt-3 text-xs text-amber-400">Claude is not connected (run `ant auth login` or set ANTHROPIC_API_KEY); analysis is disabled.</p>}
      </Card>

      <div className="space-y-4">
        <h2 className="text-sm font-semibold text-zinc-100">Style profiles</h2>
        {(styles.data ?? []).length === 0 && <Empty title="No style profiles yet">Select screenshots above and analyse them.</Empty>}
        {(styles.data ?? []).map((s) => <StyleCard key={s.id} style={s} shots={shots.data ?? []} />)}
      </div>
    </div>
  );
}

function StyleCard({ style, shots }: { style: StyleProfile; shots: Screenshot[] }) {
  const { data: templates = [] } = useTemplates();
  const { data: profile } = useProfile();
  const [props, setProps] = useState<Record<string, unknown>>(style.properties);
  const [templateId, setTemplateId] = useState<string>("");
  const save = useAction(() => {
    const weight = props.font_weight as string;
    return api.put(`/api/styles/${style.id}`, { properties: { ...props, font_weight_numeric: WEIGHTS[weight] ?? 400 } });
  }, { invalidate: ["styles"], success: "Style profile saved" });
  const apply = useAction(() => api.post(`/api/styles/${style.id}/apply`, { template_id: templateId ? Number(templateId) : undefined }),
    { invalidate: ["templates", "profile"], success: "Applied to template. Fine-tune it in Templates." });
  const del = useAction(() => api.del(`/api/styles/${style.id}`), { invalidate: ["styles"] });
  const dirty = JSON.stringify(props) !== JSON.stringify(style.properties);
  const uncertain = (style.properties.uncertain as string[] | undefined) ?? [];
  const thumbs = shots.filter((s) => style.screenshot_ids.includes(s.id));

  return (
    <Card title={<span className="flex items-center gap-2">{style.name}
      {profile?.style_profile_id === style.id && <Badge tone="blue">page style</Badge>}
      {style.manually_edited && <Badge>edited</Badge>}</span>}
    actions={<span className="text-xs text-muted">{style.model} · {formatDate(style.created_at)}</span>}>
      <div className="grid grid-cols-1 gap-5 lg:grid-cols-[120px_1fr]">
        <div className="flex gap-2 lg:flex-col">
          {thumbs.slice(0, 3).map((t) => <img key={t.id} src={t.url} className="w-20 rounded border border-line lg:w-full" alt="" />)}
        </div>
        <div className="space-y-4">
          {typeof style.properties.composition === "string" && <p className="text-sm text-zinc-300">{style.properties.composition}</p>}
          {uncertain.length > 0 && <p className="text-xs text-amber-400">Claude was uncertain about: {uncertain.join(", ")}. Check these values.</p>}
          <div className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-4">
            {FIELDS.map((f) => {
              const v = props[f.key];
              const set = (val: unknown) => setProps({ ...props, [f.key]: val });
              if (f.type === "select") return (
                <Select key={f.key} label={f.label} value={String(v ?? "")} onChange={(e) => set(e.target.value)}>
                  {f.options!.map((o) => <option key={o}>{o}</option>)}
                </Select>);
              if (f.type === "color") return (
                <label key={f.key} className="block">
                  <span className="mb-1 block text-xs font-medium text-zinc-400">{f.label}</span>
                  <div className="flex gap-2">
                    <input type="color" value={String(v ?? "#000000")} onChange={(e) => set(e.target.value.toUpperCase())} className="h-8 w-10 rounded border border-line bg-transparent" />
                    <Input value={String(v ?? "")} onChange={(e) => set(e.target.value)} />
                  </div>
                </label>);
              return <Input key={f.key} label={f.label} type={f.type} step={f.step} value={String(v ?? "")}
                onChange={(e) => set(f.type === "number" ? Number(e.target.value) : e.target.value)} />;
            })}
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <Button variant={dirty ? "primary" : "secondary"} disabled={!dirty} loading={save.isPending} onClick={() => save.mutate(undefined)}>Save changes</Button>
            <Select value={templateId} onChange={(e) => setTemplateId(e.target.value)} className="w-56">
              <option value="">Apply to: page default template</option>
              {templates.map((t) => <option key={t.id} value={t.id}>Apply to: {t.name}</option>)}
            </Select>
            <Button disabled={dirty} title={dirty ? "Save first" : ""} loading={apply.isPending} onClick={() => apply.mutate(undefined)}>Apply to template</Button>
            <Button variant="danger" className="ml-auto" onClick={() => confirm("Delete this style profile?") && del.mutate(undefined)}><Trash2 className="size-4" /></Button>
          </div>
        </div>
      </div>
    </Card>
  );
}
