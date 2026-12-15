import { useQuery } from "@tanstack/react-query";
import { Check, Clapperboard, Repeat, Sparkles, Trash2, Wand2, X } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { PostPreview } from "../components/PostPreview";
import { RenderDialog } from "../components/RenderDialog";
import {
  Badge, Button, Card, Checkbox, cx, Empty, Input, PageHeader, Select, StatusBadge, Textarea,
} from "../components/ui";
import { VideoPanel } from "../components/VideoCard";
import { api } from "../lib/api";
import { STAGE_LABELS } from "../lib/format";
import { useAction, useMusic, useProfile, useSystemStatus, useTemplates } from "../lib/hooks";
import type { Category, GenerationParams, Job, Post } from "../lib/types";

const DEFAULT_PARAMS: GenerationParams = {
  count: 10, category: "Life lessons", target_audience: "Men aged 20-40", tone: "Direct, honest, warm",
  word_count: 70, language: "English", emotional_intensity: "medium", extra_instructions: "",
};

type Filter = "all" | "draft" | "approved" | "rejected";

export default function Studio() {
  const [filter, setFilter] = useState<Filter>("draft");
  const [batch, setBatch] = useState<string>("");
  const [selectedId, setSelectedId] = useState<number | null>(null);
  const [checked, setChecked] = useState<number[]>([]);
  const [renderIds, setRenderIds] = useState<number[] | null>(null);

  const posts = useQuery({
    queryKey: ["posts", filter, batch],
    queryFn: () => api.get<Post[]>(`/api/posts?${new URLSearchParams({
      ...(filter !== "all" ? { status: filter } : {}), ...(batch ? { batch_id: batch } : {}) })}`),
    refetchInterval: (q) => (q.state.data?.some((p) => p.workflow_stage === "rendering") ? 2000 : false),
  });
  const list = useMemo(() => posts.data ?? [], [posts.data]);
  const batches = useMemo(() => [...new Set(list.map((p) => p.batch_id).filter(Boolean))] as string[], [list]);
  const selected = list.find((p) => p.id === selectedId) ?? null;

  useEffect(() => {
    if (!selected && list.length) setSelectedId(list[0].id);
  }, [list, selected]);
  useEffect(() => setChecked((c) => c.filter((id) => list.some((p) => p.id === id))), [list]);

  const bulk = useAction((action: "approve" | "reject" | "delete") =>
    api.post<{ post_ids: number[] }>("/api/posts/bulk", { post_ids: checked, action }),
  { invalidate: ["posts"], success: (r) => `Updated ${r.post_ids.length} posts`, onSuccess: () => setChecked([]) });

  const checkedPosts = list.filter((p) => checked.includes(p.id));
  const renderable = checkedPosts.filter((p) => p.status === "approved").map((p) => p.id);

  return (
    <div>
      <PageHeader title="Content Studio" description="Generate original posts with Claude, review and approve them, then render videos — all from here." />
      <div className="grid grid-cols-1 gap-5 xl:grid-cols-[300px_minmax(0,1fr)_minmax(0,1.25fr)]">
        <GeneratePanel onGenerated={(b) => { setBatch(b); setFilter("draft"); }} />

        <Card padded={false} title={
          <div className="flex items-center gap-1">
            {(["draft", "approved", "rejected", "all"] as Filter[]).map((f) => (
              <button key={f} onClick={() => setFilter(f)}
                className={cx("rounded px-2 py-1 text-xs capitalize", filter === f ? "bg-panel-2 text-zinc-100" : "text-muted hover:text-zinc-300")}>
                {f === "draft" ? "To review" : f}
              </button>
            ))}
          </div>
        } actions={
          <Select value={batch} onChange={(e) => setBatch(e.target.value)} className="h-7 w-36 py-0 text-xs">
            <option value="">All batches</option>
            {batch && !batches.includes(batch) && <option value={batch}>{batch}</option>}
            {batches.map((b) => <option key={b} value={b}>Batch {b.slice(0, 6)}</option>)}
          </Select>
        }>
          {checked.length > 0 && (
            <div className="flex flex-wrap items-center gap-2 border-b border-line bg-panel-2 px-3 py-2">
              <span className="text-xs text-muted">{checked.length} selected</span>
              <Button size="sm" onClick={() => bulk.mutate("approve")}><Check className="size-3.5" />Approve</Button>
              <Button size="sm" onClick={() => bulk.mutate("reject")}><X className="size-3.5" />Reject</Button>
              <Button size="sm" variant="primary" disabled={!renderable.length} onClick={() => setRenderIds(renderable)}
                title={renderable.length ? "" : "Only approved posts can be rendered"}>
                <Clapperboard className="size-3.5" />Render {renderable.length || ""}
              </Button>
              <Button size="sm" variant="danger" onClick={() => confirm(`Delete ${checked.length} posts?`) && bulk.mutate("delete")}>
                <Trash2 className="size-3.5" />
              </Button>
            </div>
          )}
          <div className="max-h-[calc(100vh-220px)] overflow-auto">
            {list.length > 0 && (
              <div className="flex items-center gap-2 border-b border-line px-3 py-1.5">
                <Checkbox label={<span className="text-xs text-muted">Select all ({list.length})</span>}
                  checked={checked.length === list.length} onChange={(v) => setChecked(v ? list.map((p) => p.id) : [])} />
              </div>
            )}
            {list.map((p) => (
              <div key={p.id} onClick={() => setSelectedId(p.id)}
                className={cx("flex cursor-pointer gap-2.5 border-b border-line px-3 py-2.5 hover:bg-panel-2/60",
                  selectedId === p.id && "bg-panel-2")}>
                <input type="checkbox" className="mt-1 size-4 accent-accent" checked={checked.includes(p.id)}
                  onClick={(e) => e.stopPropagation()}
                  onChange={(e) => setChecked(e.target.checked ? [...checked, p.id] : checked.filter((x) => x !== p.id))} />
                <div className="min-w-0 flex-1">
                  <div className="flex items-center justify-between gap-2">
                    <p className="truncate text-sm font-medium text-zinc-100">{p.title}</p>
                    <StatusBadge status={p.workflow_stage} label={STAGE_LABELS[p.workflow_stage]} />
                  </div>
                  <p className="mt-0.5 line-clamp-2 text-xs text-muted">{p.paragraphs[0]}</p>
                  <div className="mt-1 flex gap-1.5">
                    {p.category && <Badge>{p.category}</Badge>}
                    {p.quality_review && <Badge tone={p.quality_review.score >= 7 ? "green" : "amber"}>score {p.quality_review.score}</Badge>}
                  </div>
                </div>
              </div>
            ))}
            {!posts.isLoading && list.length === 0 && (
              <div className="p-4"><Empty icon={<Sparkles className="size-6" />} title="No posts here yet">Generate a batch with Claude on the left.</Empty></div>
            )}
          </div>
        </Card>

        {selected ? <PostEditor key={selected.id} post={selected} onRender={() => setRenderIds([selected.id])} />
          : <Card><Empty title="Select a post to edit and preview it" /></Card>}
      </div>
      <RenderDialog open={renderIds !== null} postIds={renderIds ?? []} onClose={() => setRenderIds(null)} />
    </div>
  );
}

function GeneratePanel({ onGenerated }: { onGenerated: (batchId: string) => void }) {
  const { data: profile } = useProfile();
  const { data: system } = useSystemStatus();
  const { data: categories = [] } = useQuery({ queryKey: ["categories"], queryFn: () => api.get<Category[]>("/api/categories") });
  const [p, setP] = useState<GenerationParams>(DEFAULT_PARAMS);
  const [customCategory, setCustomCategory] = useState("");
  const [loaded, setLoaded] = useState(false);
  useEffect(() => {
    if (!loaded && profile) {
      if (profile.last_generation_params) setP({ ...DEFAULT_PARAMS, ...profile.last_generation_params });
      setLoaded(true);
    }
  }, [profile, loaded]);
  const set = <K extends keyof GenerationParams>(k: K, v: GenerationParams[K]) => setP((x) => ({ ...x, [k]: v }));

  const onDone = (r: { batch_id: string; job: Job }) => onGenerated(r.batch_id);
  const gen = useAction(() => api.post<{ batch_id: string; job: Job }>("/api/posts/generate",
    { ...p, category: customCategory.trim() || p.category }),
  { invalidate: ["profile"], success: `Generating ${p.count} posts with Claude…`, onSuccess: onDone });
  const repeat = useAction(() => api.post<{ batch_id: string; job: Job }>("/api/posts/generate/repeat"),
    { success: "Generating another batch with the previous settings…", onSuccess: onDone });

  return (
    <Card title="Generate with Claude">
      <div className="space-y-3">
        {system && !system.claude.configured && (
          <p className="rounded-md border border-amber-500/30 bg-amber-500/5 p-2 text-xs text-amber-300">
            Connect Claude to enable generation: run `ant auth login` (Claude Console sign-in), or set ANTHROPIC_API_KEY in .env and restart.
          </p>
        )}
        <Select label="Category" value={p.category} onChange={(e) => set("category", e.target.value)}>
          {categories.map((c) => <option key={c.id} value={c.name}>{c.name}</option>)}
          {!categories.some((c) => c.name === p.category) && <option value={p.category}>{p.category}</option>}
        </Select>
        <Input placeholder="…or type a new category" value={customCategory} onChange={(e) => setCustomCategory(e.target.value)} />
        <div className="grid grid-cols-2 gap-3">
          <Input label="Posts" type="number" min={1} max={50} value={p.count} onChange={(e) => set("count", Number(e.target.value))} />
          <Input label="≈ Words" type="number" min={20} max={250} value={p.word_count} onChange={(e) => set("word_count", Number(e.target.value))} />
        </div>
        <Input label="Target audience" value={p.target_audience} onChange={(e) => set("target_audience", e.target.value)} />
        <Input label="Tone" value={p.tone} onChange={(e) => set("tone", e.target.value)} />
        <div className="grid grid-cols-2 gap-3">
          <Input label="Language" value={p.language} onChange={(e) => set("language", e.target.value)} />
          <Select label="Intensity" value={p.emotional_intensity}
            onChange={(e) => set("emotional_intensity", e.target.value as GenerationParams["emotional_intensity"])}>
            <option value="low">Low</option><option value="medium">Medium</option><option value="high">High</option>
          </Select>
        </div>
        <Textarea label="Extra instructions" hint="optional" rows={3} value={p.extra_instructions}
          onChange={(e) => set("extra_instructions", e.target.value)} placeholder="e.g. Avoid mentioning money" />
        <Button variant="primary" className="w-full" loading={gen.isPending} disabled={!system?.claude.configured}
          onClick={() => gen.mutate(undefined)}><Sparkles className="size-4" />Generate {p.count} posts</Button>
        <Button className="w-full" loading={repeat.isPending} disabled={!profile?.last_generation_params || !system?.claude.configured}
          onClick={() => repeat.mutate(undefined)}><Repeat className="size-4" />Repeat last batch</Button>
      </div>
    </Card>
  );
}

function usePostAction(postId: number, path: string, success: string) {
  return useAction((body?: object) => api.post<Post>(`/api/posts/${postId}/${path}`, body),
    { invalidate: ["posts"], success });
}

function PostEditor({ post, onRender }: { post: Post; onRender: () => void }) {
  const { data: music = [] } = useMusic();
  const { data: templates = [] } = useTemplates();
  const { data: system } = useSystemStatus();
  const [text, setText] = useState(post.paragraphs.join("\n\n"));
  const [title, setTitle] = useState(post.title);
  const [caption, setCaption] = useState(post.facebook_caption);
  const [tags, setTags] = useState(post.hashtags.join(" "));
  const [instruction, setInstruction] = useState("");

  // Server-side changes (improve/regenerate) replace local edits.
  useEffect(() => {
    setText(post.paragraphs.join("\n\n"));
    setTitle(post.title);
    setCaption(post.facebook_caption);
    setTags(post.hashtags.join(" "));
  }, [post.updated_at, post.paragraphs, post.title, post.facebook_caption, post.hashtags]);

  const paragraphs = text.split(/\n\s*\n/).map((s) => s.trim()).filter(Boolean);
  const dirty = paragraphs.join("\n\n") !== post.paragraphs.join("\n\n") || title !== post.title ||
    caption !== post.facebook_caption || tags !== post.hashtags.join(" ");
  const inv = ["posts"];
  const save = useAction(() => api.put<Post>(`/api/posts/${post.id}`, {
    paragraphs, title, facebook_caption: caption, hashtags: tags.split(/[\s,]+/).filter(Boolean),
  }), { invalidate: inv, success: "Saved" });
  const patch = useAction((body: object) => api.put<Post>(`/api/posts/${post.id}`, body), { invalidate: inv });
  const approve = usePostAction(post.id, "approve", "Post approved");
  const reject = usePostAction(post.id, "reject", "Post rejected");
  const regenerate = usePostAction(post.id, "regenerate", "Rewritten from scratch");
  const improve = usePostAction(post.id, "improve", "Post improved");
  const recaption = usePostAction(post.id, "caption", "New caption and hashtags");
  const review = usePostAction(post.id, "review", "Review complete");
  const claudeOff = !system?.claude.configured;
  const anyClaude = regenerate.isPending || improve.isPending || recaption.isPending || review.isPending;
  const video = post.latest_video;

  return (
    <div className="grid grid-cols-1 gap-5 min-[1900px]:grid-cols-[minmax(0,1fr)_280px]">
      <Card title={<span className="flex items-center gap-2">Post #{post.id} <StatusBadge status={post.status} /></span>}
        actions={<span className="text-xs text-muted">~{post.estimated_reading_time}s read</span>}>
        <div className="space-y-3">
          <Input label="Internal title" value={title} onChange={(e) => setTitle(e.target.value)} />
          <Textarea label="Post text" hint="blank line = new paragraph" rows={10} value={text} onChange={(e) => setText(e.target.value)} />
          <Textarea label="Facebook caption" rows={3} value={caption} onChange={(e) => setCaption(e.target.value)} />
          <Input label="Hashtags" hint="space separated" value={tags} onChange={(e) => setTags(e.target.value)} />
          <div className="flex flex-wrap gap-2">
            <Button variant={dirty ? "primary" : "secondary"} disabled={!dirty || !paragraphs.length} loading={save.isPending}
              onClick={() => save.mutate(undefined)}>Save{post.status === "approved" && dirty ? " (needs re-approval)" : ""}</Button>
            {post.status !== "approved" && <Button disabled={dirty} loading={approve.isPending} onClick={() => approve.mutate(undefined)}
              title={dirty ? "Save your edits first" : ""}><Check className="size-4" />Approve</Button>}
            {post.status !== "rejected" && <Button variant="danger" loading={reject.isPending} onClick={() => reject.mutate(undefined)}><X className="size-4" />Reject</Button>}
          </div>

          <div className="space-y-2 rounded-md border border-line p-3">
            <p className="text-xs font-medium text-zinc-400">Claude tools</p>
            <div className="flex gap-2">
              <Input placeholder="Instruction, e.g. make the hook sharper" value={instruction} onChange={(e) => setInstruction(e.target.value)} />
              <Button disabled={claudeOff || anyClaude || dirty} loading={improve.isPending}
                onClick={() => improve.mutate({ instruction })}><Wand2 className="size-4" />Improve</Button>
            </div>
            <div className="flex flex-wrap gap-2">
              <Button size="sm" disabled={claudeOff || anyClaude} loading={regenerate.isPending}
                onClick={() => confirm("Replace this post with a completely new one?") && regenerate.mutate(undefined)}>Regenerate</Button>
              <Button size="sm" disabled={claudeOff || anyClaude || dirty} loading={recaption.isPending} onClick={() => recaption.mutate(undefined)}>New caption & hashtags</Button>
              <Button size="sm" disabled={claudeOff || anyClaude || dirty} loading={review.isPending} onClick={() => review.mutate(undefined)}>Quality review</Button>
            </div>
            {post.quality_review && (
              <div className="space-y-1 pt-1 text-xs">
                <p><Badge tone={post.quality_review.score >= 7 ? "green" : "amber"}>Score {post.quality_review.score}/10 · {post.quality_review.verdict}</Badge>
                  <span className="ml-2 text-muted">suggested category: {post.quality_review.suggested_category}</span></p>
                {post.quality_review.issues.map((i) => <p key={i} className="text-amber-300/90">– {i}</p>)}
                {post.quality_review.cliches_found.length > 0 && <p className="text-red-300/90">Clichés: {post.quality_review.cliches_found.join(", ")}</p>}
              </div>
            )}
          </div>

          <div className="grid grid-cols-3 gap-3">
            <Select label="Music" value={post.music_track_id ?? ""} onChange={(e) =>
              patch.mutate(e.target.value ? { music_track_id: Number(e.target.value) } : { clear_music: true })}>
              <option value="">Page default</option>
              {music.map((m) => <option key={m.id} value={m.id}>{m.name}</option>)}
            </Select>
            <Select label="Template" value={post.template_id ?? ""} onChange={(e) => e.target.value && patch.mutate({ template_id: Number(e.target.value) })}>
              <option value="">Page default</option>
              {templates.map((t) => <option key={t.id} value={t.id}>{t.name}</option>)}
            </Select>
            <Input label="Duration (s)" type="number" min={3} max={600} placeholder="default"
              defaultValue={post.duration_seconds ?? ""} onBlur={(e) => e.target.value && patch.mutate({ duration_seconds: Number(e.target.value) })} />
          </div>
        </div>
      </Card>

      <div className="flex flex-wrap items-start gap-4 min-[1900px]:flex-col">
        <PostPreview paragraphs={paragraphs} templateId={post.template_id} displayWidth={260} />
        <Card title="Video" className="w-full max-w-[300px] flex-1">
          {video ? <VideoPanel video={video} compact /> : <p className="mb-3 text-xs text-muted">No video rendered yet.</p>}
          {(!video || video.publications.length > 0) && (
            <Button className="mt-3 w-full" variant="primary" disabled={post.status !== "approved"} onClick={onRender}
              title={post.status !== "approved" ? "Approve the post first" : ""}>
              <Clapperboard className="size-4" />Render video
            </Button>
          )}
        </Card>
      </div>
    </div>
  );
}
