import { useEffect, useRef, useState } from "react";
import type { TemplateSettings } from "../lib/types";
import { Spinner } from "./ui";

interface Props {
  postId?: number;
  paragraphs?: string[];
  templateId?: number | null;
  overrides?: TemplateSettings;
  width?: number;        // rendered canvas width (default 1080)
  height?: number;       // rendered canvas height (default 1920)
  displayWidth?: number; // on-screen width in px
  refreshKey?: unknown;  // change to force a refetch (e.g. after saving the profile)
}

/** Shows the exact HTML the renderer will screenshot, scaled into a phone-sized frame. */
export function PostPreview({ postId, paragraphs, templateId, overrides, width = 1080, height = 1920,
  displayWidth = 270, refreshKey }: Props) {
  const [html, setHtml] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const seq = useRef(0);
  const body = JSON.stringify({ post_id: postId, paragraphs, template_id: templateId ?? undefined, overrides });

  useEffect(() => {
    const id = ++seq.current;
    const t = setTimeout(async () => {
      try {
        const res = await fetch("/api/preview", { method: "POST", headers: { "Content-Type": "application/json" }, body });
        const text = await res.text();
        if (id !== seq.current) return;
        if (!res.ok) throw new Error(text);
        setHtml(text);
        setError(null);
      } catch (e) {
        if (id === seq.current) setError(e instanceof Error ? e.message : String(e));
      }
    }, 250); // debounce typing in editors
    return () => clearTimeout(t);
  }, [body, refreshKey]);

  const scale = displayWidth / width;
  return (
    <div className="relative overflow-hidden rounded-xl border border-line bg-black shadow-xl"
      style={{ width: displayWidth, height: height * scale }}>
      {html ? (
        <iframe
          title="Post preview"
          srcDoc={html}
          sandbox="allow-scripts"
          style={{ width, height, transform: `scale(${scale})`, transformOrigin: "0 0", border: 0 }}
        />
      ) : (
        <div className="flex h-full items-center justify-center">{error ? <p className="p-3 text-xs text-red-400">{error}</p> : <Spinner />}</div>
      )}
    </div>
  );
}
