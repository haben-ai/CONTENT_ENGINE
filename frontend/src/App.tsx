import {
  BarChart3, Film, Images, LayoutDashboard, LayoutTemplate, Music2, PenLine, Send, Settings,
} from "lucide-react";
import { NavLink, Route, Routes } from "react-router-dom";
import { cx, ProgressBar } from "./components/ui";
import { useActiveJobs, useProfile, useSystemStatus } from "./lib/hooks";
import { JOB_LABELS } from "./lib/format";
import Analytics from "./pages/Analytics";
import Dashboard from "./pages/Dashboard";
import MusicLibrary from "./pages/MusicLibrary";
import Publishing from "./pages/Publishing";
import References from "./pages/References";
import SettingsPage from "./pages/Settings";
import Studio from "./pages/Studio";
import Templates from "./pages/Templates";
import VideoLibrary from "./pages/VideoLibrary";

const NAV = [
  { to: "/", label: "Dashboard", icon: LayoutDashboard },
  { to: "/references", label: "Reference Library", icon: Images },
  { to: "/studio", label: "Content Studio", icon: PenLine },
  { to: "/templates", label: "Templates", icon: LayoutTemplate },
  { to: "/music", label: "Music Library", icon: Music2 },
  { to: "/videos", label: "Video Library", icon: Film },
  { to: "/publishing", label: "Publishing", icon: Send },
  { to: "/analytics", label: "Analytics", icon: BarChart3 },
  { to: "/settings", label: "Settings", icon: Settings },
];

function Sidebar() {
  const { data: profile } = useProfile();
  const { data: system } = useSystemStatus();
  return (
    <aside className="flex w-60 shrink-0 flex-col border-r border-line bg-panel">
      <div className="flex items-center gap-2.5 border-b border-line px-4 py-4">
        {profile?.profile_image_url ? (
          <img src={profile.profile_image_url} className="size-8 rounded-full object-cover" alt="" />
        ) : (
          <div className="flex size-8 items-center justify-center rounded-full bg-zinc-800 text-xs font-bold">CF</div>
        )}
        <div className="min-w-0">
          <p className="truncate text-sm font-semibold text-zinc-100">{profile?.page_name ?? "Content Factory"}</p>
          <p className="truncate text-xs text-muted">{profile?.username ?? ""}</p>
        </div>
      </div>
      <nav className="flex-1 space-y-0.5 p-2">
        {NAV.map(({ to, label, icon: Icon }) => (
          <NavLink key={to} to={to} end={to === "/"}
            className={({ isActive }) => cx(
              "flex items-center gap-2.5 rounded-md px-3 py-2 text-sm transition-colors",
              isActive ? "bg-panel-2 text-zinc-50" : "text-zinc-400 hover:bg-panel-2/60 hover:text-zinc-200",
            )}>
            <Icon className="size-4" />
            {label}
          </NavLink>
        ))}
      </nav>
      {system && (
        <div className="space-y-1.5 border-t border-line p-4 text-xs">
          <StatusDot ok={system.claude.configured} label={system.claude.configured ? `Claude · ${system.claude.model}` : "Claude not configured"} />
          <StatusDot ok={system.ffmpeg && system.ffprobe} label={system.ffmpeg ? "FFmpeg ready" : "FFmpeg missing"} />
          <StatusDot ok={system.meta.oauth_configured} neutral label={system.meta.oauth_configured ? "Meta app configured" : "Meta app not configured"} />
        </div>
      )}
    </aside>
  );
}

function StatusDot({ ok, label, neutral }: { ok: boolean; label: string; neutral?: boolean }) {
  return (
    <div className="flex items-center gap-2 text-muted">
      <span className={cx("size-1.5 rounded-full", ok ? "bg-emerald-500" : neutral ? "bg-zinc-600" : "bg-amber-500")} />
      <span className="truncate">{label}</span>
    </div>
  );
}

function JobStrip() {
  const { data } = useActiveJobs();
  if (!data?.length) return null;
  const running = data.filter((j) => j.status === "running");
  const shown = running[0] ?? data[0];
  return (
    <div className="flex items-center gap-4 border-b border-line bg-panel px-6 py-2 text-xs">
      <span className="font-medium text-zinc-300">
        {running.length} running · {data.length - running.length} queued
      </span>
      <span className="text-muted">
        {JOB_LABELS[shown.type] ?? shown.type}: {shown.progress_message}
      </span>
      <div className="w-48"><ProgressBar value={shown.progress} /></div>
    </div>
  );
}

export default function App() {
  return (
    <div className="flex h-full">
      <Sidebar />
      <div className="flex min-w-0 flex-1 flex-col">
        <JobStrip />
        <main className="flex-1 overflow-auto px-8 py-7">
          <Routes>
            <Route path="/" element={<Dashboard />} />
            <Route path="/references" element={<References />} />
            <Route path="/studio" element={<Studio />} />
            <Route path="/templates" element={<Templates />} />
            <Route path="/music" element={<MusicLibrary />} />
            <Route path="/videos" element={<VideoLibrary />} />
            <Route path="/publishing" element={<Publishing />} />
            <Route path="/analytics" element={<Analytics />} />
            <Route path="/settings" element={<SettingsPage />} />
          </Routes>
        </main>
      </div>
    </div>
  );
}
