import { Plus, Star, Trash2 } from "lucide-react";
import { useEffect, useState } from "react";
import { PostPreview } from "../components/PostPreview";
import { Badge, Button, Card, Checkbox, cx, Input, PageHeader, Select, Slider, Textarea } from "../components/ui";
import { api } from "../lib/api";
import { useAction, useProfile, useTemplates } from "../lib/hooks";
import type { Template, TemplateSettings } from "../lib/types";

const FONTS = [
  "Helvetica Neue, Helvetica, Arial, sans-serif",
  "Arial, Helvetica, sans-serif",
  "Inter, Helvetica, Arial, sans-serif",
  "Roboto, Helvetica, Arial, sans-serif",
  "Georgia, Times New Roman, serif",
  "Menlo, Consolas, monospace",
];

const SAMPLE = `You don't need everyone to understand your decisions.

Some people only knew the version of you that stayed quiet and said yes to everything. Of course your growth looks like a problem to them.

Explain yourself less. Protect your peace more.`;

export default function Templates() {
  const { data: templates = [] } = useTemplates();
  const { data: profile } = useProfile();
  const [activeId, setActiveId] = useState<number | null>(null);
  const active = templates.find((t) => t.id === activeId) ?? templates.find((t) => t.is_default) ?? templates[0];
  const create = useAction(() => api.post<Template>("/api/templates", {
    name: `Copy of ${active?.name ?? "template"}`, kind: active?.kind ?? "social_post", settings: active?.settings ?? {},
  }), { invalidate: ["templates"], success: "Template duplicated", onSuccess: (t) => setActiveId(t.id) });

  return (
    <div>
      <PageHeader title="Templates" description="Adjust the reusable visual layout. The preview shows exactly what the renderer captures; text size shrinks automatically to fit long posts."
        actions={<Button onClick={() => create.mutate(undefined)} loading={create.isPending}><Plus className="size-4" />Duplicate</Button>} />
      <div className="mb-4 flex flex-wrap gap-2">
        {templates.map((t) => (
          <button key={t.id} onClick={() => setActiveId(t.id)}
            className={cx("flex items-center gap-1.5 rounded-md border px-3 py-1.5 text-sm",
              active?.id === t.id ? "border-accent bg-panel-2 text-zinc-100" : "border-line text-zinc-400 hover:text-zinc-200")}>
            {t.name}{t.is_default && <Star className="size-3 fill-current text-amber-400" />}
            {profile?.default_template_id === t.id && <Badge tone="blue">page default</Badge>}
          </button>
        ))}
      </div>
      {active && <TemplateEditor key={active.id} template={active} profileWidth={profile?.video_width} profileHeight={profile?.video_height} />}
    </div>
  );
}

function TemplateEditor({ template, profileWidth = 1080, profileHeight = 1920 }: { template: Template; profileWidth?: number; profileHeight?: number }) {
  const [name, setName] = useState(template.name);
  const [s, setS] = useState<TemplateSettings>(template.effective_settings);
  const [sample, setSample] = useState(SAMPLE);
  useEffect(() => setS(template.effective_settings), [template.effective_settings]);
  const set = (k: string, v: string | number | boolean) => setS((x) => ({ ...x, [k]: v }));
  const num = (k: string) => Number(s[k] ?? 0);
  const save = useAction(() => api.put(`/api/templates/${template.id}`, { name, kind: template.kind, settings: s, is_default: template.is_default }),
    { invalidate: ["templates"], success: "Template saved" });
  const makeDefault = useAction(() => api.put(`/api/templates/${template.id}`, { name, kind: template.kind, settings: s, is_default: true }),
    { invalidate: ["templates"], success: "Set as default template" });
  const del = useAction(() => api.del(`/api/templates/${template.id}`), { invalidate: ["templates"], success: "Template deleted" });
  const dirty = JSON.stringify(s) !== JSON.stringify(template.effective_settings) || name !== template.name;
  const paragraphs = sample.split(/\n\s*\n/).map((p) => p.trim()).filter(Boolean);

  return (
    <div className="grid grid-cols-1 gap-5 lg:grid-cols-[minmax(0,1fr)_auto]">
      <Card title="Layout & typography" actions={<>
        {!template.is_default && <Button size="sm" variant="ghost" onClick={() => makeDefault.mutate(undefined)}><Star className="size-3.5" />Make default</Button>}
        <Button size="sm" variant="danger" onClick={() => confirm("Delete this template?") && del.mutate(undefined)}><Trash2 className="size-3.5" /></Button>
        <Button size="sm" variant="primary" disabled={!dirty} loading={save.isPending} onClick={() => save.mutate(undefined)}>Save</Button>
      </>}>
        <div className="space-y-5">
          <Input label="Template name" value={name} onChange={(e) => setName(e.target.value)} />
          <div className="grid grid-cols-1 gap-x-6 gap-y-4 md:grid-cols-2">
            <Select label="Font family" value={String(s.font_family)} onChange={(e) => set("font_family", e.target.value)}>
              {[...new Set([String(s.font_family), ...FONTS])].map((f) => <option key={f} value={f}>{f.split(",")[0]}</option>)}
            </Select>
            <Select label="Text alignment" value={String(s.text_alignment)} onChange={(e) => set("text_alignment", e.target.value)}>
              {["left", "center", "right", "justify"].map((a) => <option key={a}>{a}</option>)}
            </Select>
            <Slider label="Max font size" unit="px" min={24} max={120} value={num("font_size")} onChange={(v) => set("font_size", v)} />
            <Slider label="Min font size (auto-fit floor)" unit="px" min={16} max={num("font_size")} value={Math.min(num("min_font_size"), num("font_size"))} onChange={(v) => set("min_font_size", v)} />
            <Slider label="Font weight" min={300} max={800} step={100} value={num("font_weight")} onChange={(v) => set("font_weight", v)} />
            <Slider label="Line height" min={1} max={2.2} step={0.05} value={num("line_height")} onChange={(v) => set("line_height", v)} />
            <Slider label="Paragraph spacing" unit="em" min={0} max={3} step={0.05} value={num("paragraph_spacing")} onChange={(v) => set("paragraph_spacing", v)} />
            <Slider label="Top margin" unit="px" min={0} max={900} step={10} value={num("top_margin")} onChange={(v) => set("top_margin", v)} />
            <Slider label="Bottom margin" unit="px" min={0} max={600} step={10} value={num("bottom_margin")} onChange={(v) => set("bottom_margin", v)} />
            <Slider label="Horizontal margins" unit="px" min={0} max={300} step={2} value={num("horizontal_margin")} onChange={(v) => set("horizontal_margin", v)} />
            <Slider label="Profile image size" unit="px" min={40} max={300} step={2} value={num("profile_image_size")} onChange={(v) => set("profile_image_size", v)} />
            <Slider label="Header spacing" unit="px" min={0} max={300} step={2} value={num("header_spacing")} onChange={(v) => set("header_spacing", v)} />
            <Slider label="Page name size" unit="px" min={20} max={90} value={num("page_name_size")} onChange={(v) => set("page_name_size", v)} />
            <Slider label="Username size" unit="px" min={16} max={80} value={num("username_size")} onChange={(v) => set("username_size", v)} />
            <Select label="Vertical position" value={String(s.vertical_position)} onChange={(e) => set("vertical_position", e.target.value)}>
              <option value="top">Top</option><option value="center">Centred</option>
            </Select>
            <div className="flex items-end pb-1.5">
              <Checkbox label="Show header (avatar, name, username)" checked={Boolean(s.show_header)} onChange={(v) => set("show_header", v)} />
            </div>
          </div>
          <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
            {[["background_color", "Background"], ["text_color", "Text"], ["page_name_color", "Page name"], ["username_color", "Username"]].map(([k, label]) => (
              <label key={k} className="block">
                <span className="mb-1 block text-xs font-medium text-zinc-400">{label}</span>
                <div className="flex items-center gap-2">
                  <input type="color" value={String(s[k])} onChange={(e) => set(k, e.target.value.toUpperCase())} className="h-8 w-10 rounded border border-line bg-transparent" />
                  <span className="font-mono text-xs text-muted">{String(s[k])}</span>
                </div>
              </label>
            ))}
          </div>
          <p className="text-xs text-muted">Sizes are defined for a 1080 px wide canvas and scale to the page's resolution ({profileWidth}×{profileHeight}). Brand overrides set in Settings take precedence over these values.</p>
          <Textarea label="Preview text" hint="blank line = new paragraph" rows={6} value={sample} onChange={(e) => setSample(e.target.value)} />
        </div>
      </Card>
      <div className="lg:sticky lg:top-0 lg:self-start">
        <PostPreview paragraphs={paragraphs} templateId={template.id} overrides={s} width={profileWidth} height={profileHeight} displayWidth={300} />
      </div>
    </div>
  );
}
