import { useQuery } from "@tanstack/react-query";
import { CalendarClock, Download, ExternalLink, Link2 as Facebook, KeyRound, RefreshCw, RotateCw, Send, Unplug } from "lucide-react";
import { useEffect, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { Badge, Button, Card, Checkbox, cx, Empty, Input, Modal, PageHeader, Select, StatusBadge, useToast } from "../components/ui";
import { api } from "../lib/api";
import { formatDate, formatDuration, localInputToIso } from "../lib/format";
import { useAction } from "../lib/hooks";
import type { Account, Publication, Video } from "../lib/types";

interface PubStatus { oauth_configured: boolean; graph_version: string; scopes: string[]; accounts: Account[] }

export default function Publishing() {
  const toast = useToast();
  const [params, setParams] = useSearchParams();
  const status = useQuery({ queryKey: ["publications", "status"], queryFn: () => api.get<PubStatus>("/api/publishing/status") });
  const pubs = useQuery({
    queryKey: ["publications", "list"], queryFn: () => api.get<Publication[]>("/api/publishing/publications"),
    refetchInterval: (q) => (q.state.data?.some((p) => p.status === "uploading" || p.status === "processing") ? 3000 : false),
  });
  const ready = useQuery({ queryKey: ["videos", "approved"], queryFn: () => api.get<Video[]>("/api/videos?status=rendered&approval_status=approved") });
  const [selected, setSelected] = useState<number[]>([]);
  const [publishOpen, setPublishOpen] = useState(false);
  const [manualOpen, setManualOpen] = useState(false);

  useEffect(() => {
    const err = params.get("error"), ok = params.get("connected");
    if (err) toast(`Facebook connection failed: ${err}`, "error");
    if (ok) toast(`Connected ${ok} Facebook Page(s)`, "success");
    if (err || ok) setParams({}, { replace: true });
  }, [params, setParams, toast]);

  const connect = useAction(() => api.get<{ url: string }>("/api/publishing/facebook/oauth/start"),
    { onSuccess: (r) => { window.location.href = r.url; } });
  const activate = useAction((id: number) => api.post(`/api/publishing/accounts/${id}/activate`), { invalidate: ["publications"], success: "Active page changed" });
  const disconnect = useAction((id: number) => api.del(`/api/publishing/accounts/${id}`), { invalidate: ["publications"], success: "Disconnected" });
  const refresh = useAction((id: number) => api.post(`/api/publishing/publications/${id}/refresh`), { invalidate: ["publications"] });
  const retry = useAction((id: number) => api.post(`/api/publishing/publications/${id}/retry`), { invalidate: ["publications"], success: "Publishing retried" });

  const accounts = (status.data?.accounts ?? []).filter((a) => a.last_error !== "Disconnected");
  const active = accounts.find((a) => a.is_active);
  const publishedVideoIds = new Set((pubs.data ?? []).filter((p) => p.status !== "failed").map((p) => p.video_id));
  const queue = (ready.data ?? []).filter((v) => !publishedVideoIds.has(v.id));

  return (
    <div className="space-y-6">
      <PageHeader title="Publishing" description="Publish approved videos to your Facebook Page as Reels via the official Meta Graph API, or download MP4s for manual upload." />

      <Card title="Facebook Page connection" actions={<>
        <Button size="sm" variant="ghost" onClick={() => setManualOpen(true)}><KeyRound className="size-3.5" />Use a Page token</Button>
        <Button size="sm" variant="primary" disabled={!status.data?.oauth_configured} loading={connect.isPending}
          title={status.data?.oauth_configured ? "" : "Set META_APP_ID and META_APP_SECRET"} onClick={() => connect.mutate(undefined)}>
          <Facebook className="size-3.5" />Connect with Facebook
        </Button>
      </>}>
        {!status.data?.oauth_configured && (
          <p className="mb-3 rounded-md border border-line bg-surface p-3 text-xs text-muted">
            Facebook Login is not configured. Add <code>META_APP_ID</code>, <code>META_APP_SECRET</code> and <code>META_REDIRECT_URI</code> to <code>.env</code> (see README → Facebook setup), or connect with an existing Page access token.
            Everything else works without Facebook: download MP4s from the Video Library and upload them manually.
          </p>
        )}
        {accounts.length === 0 ? <p className="text-sm text-muted">No Facebook Page connected.</p> : (
          <ul className="divide-y divide-line">
            {accounts.map((a) => (
              <li key={a.id} className="flex items-center gap-3 py-2 text-sm">
                <Facebook className="size-4 text-blue-400" />
                <span className="font-medium text-zinc-100">{a.name}</span>
                <span className="text-xs text-muted">Page ID {a.page_id}</span>
                {a.is_active ? <Badge tone="green">active</Badge> : <Button size="sm" variant="ghost" onClick={() => activate.mutate(a.id)}>Make active</Button>}
                <Button size="sm" variant="ghost" className="ml-auto" onClick={() => confirm(`Disconnect ${a.name}?`) && disconnect.mutate(a.id)}><Unplug className="size-3.5" /></Button>
              </li>
            ))}
          </ul>
        )}
      </Card>

      <Card title={`Ready to publish (${queue.length})`} actions={
        <Button size="sm" variant="primary" disabled={!selected.length || !active} onClick={() => setPublishOpen(true)}
          title={active ? "" : "Connect a Facebook Page first"}><Send className="size-3.5" />Publish / schedule {selected.length || ""}</Button>
      } padded={false}>
        {queue.length === 0 ? <div className="p-4"><Empty title="No approved videos waiting">Approve rendered videos in the Video Library.</Empty></div> : (
          <ul className="divide-y divide-line">
            {queue.map((v) => (
              <li key={v.id} className="flex items-center gap-3 px-4 py-2">
                <Checkbox label="" checked={selected.includes(v.id)} onChange={(on) => setSelected(on ? [...selected, v.id] : selected.filter((x) => x !== v.id))} />
                {v.thumbnail_url && <img src={v.thumbnail_url} className="h-14 w-8 rounded object-cover" alt="" />}
                <div className="min-w-0 flex-1">
                  <p className="truncate text-sm text-zinc-100">{v.post.title}</p>
                  <p className="truncate text-xs text-muted">{v.post.facebook_caption}</p>
                </div>
                <Badge>{formatDuration(v.duration_seconds)}</Badge>
                <a href={`/api/videos/${v.id}/download`} download title="Download MP4"><Button size="sm" variant="ghost"><Download className="size-3.5" /></Button></a>
              </li>
            ))}
          </ul>
        )}
      </Card>

      <Card title="Publications" padded={false}>
        {(pubs.data ?? []).length === 0 ? <div className="p-4"><Empty title="Nothing published yet" /></div> : (
          <table className="w-full text-sm">
            <thead className="border-b border-line text-left text-xs text-muted">
              <tr><th className="px-4 py-2 font-medium">Post</th><th className="font-medium">Page</th><th className="font-medium">Status</th><th className="font-medium">When</th><th /></tr>
            </thead>
            <tbody className="divide-y divide-line">
              {pubs.data!.map((p) => (
                <tr key={p.id} className="align-top">
                  <td className="px-4 py-2.5">
                    <p className="text-zinc-100">{p.post_title}</p>
                    {p.error && <p className="mt-0.5 max-w-lg text-xs text-red-400">{p.error}</p>}
                  </td>
                  <td className="py-2.5 text-muted">{p.account_name} · {p.publish_type}</td>
                  <td className="py-2.5"><StatusBadge status={p.status} /></td>
                  <td className="py-2.5 text-xs text-muted">{p.status === "scheduled" ? `for ${formatDate(p.scheduled_for)}` : formatDate(p.published_at ?? p.created_at)}</td>
                  <td className="py-2.5 pr-4">
                    <div className="flex justify-end gap-1">
                      {p.permalink && <a href={p.permalink} target="_blank" rel="noreferrer"><Button size="sm" variant="ghost"><ExternalLink className="size-3.5" /></Button></a>}
                      {p.platform_video_id && p.status !== "failed" && <Button size="sm" variant="ghost" title="Check status" onClick={() => refresh.mutate(p.id)}><RefreshCw className="size-3.5" /></Button>}
                      {p.status === "failed" && <Button size="sm" onClick={() => retry.mutate(p.id)}><RotateCw className="size-3.5" />Retry</Button>}
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Card>

      <PublishDialog open={publishOpen} videoIds={selected} accounts={accounts} activeId={active?.id}
        onClose={() => setPublishOpen(false)} onDone={() => setSelected([])} />
      <ManualTokenDialog open={manualOpen} onClose={() => setManualOpen(false)} />
    </div>
  );
}

function PublishDialog({ open, videoIds, accounts, activeId, onClose, onDone }:
  { open: boolean; videoIds: number[]; accounts: Account[]; activeId?: number; onClose: () => void; onDone: () => void }) {
  const [mode, setMode] = useState<"now" | "schedule">("now");
  const [type, setType] = useState<"reel" | "video">("reel");
  const [account, setAccount] = useState<string>("");
  const [when, setWhen] = useState("");
  const [interval, setIntervalHours] = useState(24);
  const go = useAction(() => api.post<{ publications: Publication[] }>("/api/publishing/publish", {
    video_ids: videoIds, publish_type: type, account_id: account ? Number(account) : activeId,
    scheduled_for: mode === "schedule" ? localInputToIso(when) : undefined, interval_hours: interval,
  }), { invalidate: ["publications", "videos"], success: (r) => `${r.publications.length} video(s) sent to Facebook`, onSuccess: () => { onClose(); onDone(); } });

  return (
    <Modal open={open} onClose={onClose} title={`Publish ${videoIds.length} video(s)`}>
      <div className="space-y-4">
        <Select label="Facebook Page" value={account || String(activeId ?? "")} onChange={(e) => setAccount(e.target.value)}>
          {accounts.map((a) => <option key={a.id} value={a.id}>{a.name}</option>)}
        </Select>
        <Select label="Format" value={type} onChange={(e) => setType(e.target.value as "reel" | "video")}>
          <option value="reel">Reel (recommended for 9:16, 3–90 s)</option>
          <option value="video">Standard Page video</option>
        </Select>
        <div className="flex gap-2">
          {(["now", "schedule"] as const).map((m) => (
            <button key={m} onClick={() => setMode(m)} className={cx("flex-1 rounded-md border px-3 py-2 text-sm",
              mode === m ? "border-accent bg-panel-2 text-zinc-100" : "border-line text-muted")}>
              {m === "now" ? "Publish now" : <span className="inline-flex items-center gap-1.5"><CalendarClock className="size-4" />Schedule</span>}
            </button>
          ))}
        </div>
        {mode === "schedule" && (
          <div className="grid grid-cols-2 gap-3">
            <Input label="First post at" type="datetime-local" value={when} onChange={(e) => setWhen(e.target.value)} />
            <Input label="Then every (hours)" type="number" min={0.25} max={168} step={0.25} value={interval} onChange={(e) => setIntervalHours(Number(e.target.value))} />
            <p className="col-span-2 text-xs text-muted">Facebook accepts schedules from 10 minutes up to 29 days ahead. Scheduling is handled by Facebook, so this app doesn't need to be running at publish time.</p>
          </div>
        )}
        <div className="flex justify-end gap-2 pt-2">
          <Button variant="ghost" onClick={onClose}>Cancel</Button>
          <Button variant="primary" disabled={mode === "schedule" && !when} loading={go.isPending} onClick={() => go.mutate(undefined)}>
            {mode === "now" ? "Publish" : "Schedule"}
          </Button>
        </div>
      </div>
    </Modal>
  );
}

function ManualTokenDialog({ open, onClose }: { open: boolean; onClose: () => void }) {
  const [pageId, setPageId] = useState("");
  const [token, setToken] = useState("");
  const go = useAction(() => api.post<Account>("/api/publishing/accounts/manual", { page_id: pageId.trim(), access_token: token.trim() }),
    { invalidate: ["publications"], success: (a) => `Connected ${a.name}`, onSuccess: () => { setToken(""); onClose(); } });
  return (
    <Modal open={open} onClose={onClose} title="Connect with a Page access token">
      <div className="space-y-3">
        <p className="text-xs text-muted">For pages managed through Meta Business Suite with a system-user token. The token needs <code>pages_manage_posts</code>, <code>pages_read_engagement</code> and <code>read_insights</code>. It is verified with Facebook, encrypted, and stored only on the server.</p>
        <Input label="Page ID" value={pageId} onChange={(e) => setPageId(e.target.value)} />
        <Input label="Page access token" type="password" autoComplete="off" value={token} onChange={(e) => setToken(e.target.value)} />
        <div className="flex justify-end gap-2 pt-2">
          <Button variant="ghost" onClick={onClose}>Cancel</Button>
          <Button variant="primary" disabled={!pageId || token.length < 20} loading={go.isPending} onClick={() => go.mutate(undefined)}>Verify & connect</Button>
        </div>
      </div>
    </Modal>
  );
}
