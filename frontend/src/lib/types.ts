export type PostStatus = "draft" | "approved" | "rejected";
export type JobStatus = "queued" | "running" | "succeeded" | "failed" | "cancelled";

export interface Job {
  id: number;
  type: string;
  status: JobStatus;
  progress: number;
  progress_message: string | null;
  error: string | null;
  attempts: number;
  max_attempts: number;
  result: Record<string, unknown> | null;
  payload: Record<string, unknown>;
  post_id: number | null;
  video_id: number | null;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
}

export interface QcCheck { name: string; passed: boolean; detail: string }
export interface QcReport { passed: boolean; checks: QcCheck[]; warnings: string[]; font_size_px?: number }

export interface VideoSummary {
  id: number;
  post_id: number;
  status: "pending" | "rendering" | "rendered" | "failed";
  approval_status: "pending" | "approved" | "rejected";
  progress: number;
  video_url: string | null;
  thumbnail_url: string | null;
  image_url: string | null;
  duration_seconds: number;
  width: number;
  height: number;
  fps: number;
  music_track_id: number | null;
  music_name: string | null;
  template_id: number | null;
  audio_volume: number | null;
  fade_in_seconds: number | null;
  fade_out_seconds: number | null;
  file_size_bytes: number | null;
  qc_report: QcReport | null;
  error: string | null;
  rendered_at: string | null;
  created_at: string;
  publications: { id: number; status: string; permalink: string | null }[];
}

export interface QualityReview {
  score: number;
  verdict: "pass" | "revise";
  strengths: string[];
  issues: string[];
  cliches_found: string[];
  suggested_category: string;
}

export interface Post {
  id: number;
  title: string;
  category: string | null;
  category_id: number | null;
  batch_id: string | null;
  paragraphs: string[];
  full_text: string;
  facebook_caption: string;
  hashtags: string[];
  estimated_reading_time: number;
  status: PostStatus;
  quality_review: QualityReview | null;
  music_track_id: number | null;
  template_id: number | null;
  duration_seconds: number | null;
  workflow_stage: string;
  created_at: string;
  updated_at: string;
  latest_video?: VideoSummary | null;
}

export interface Video extends VideoSummary { post: Post }

export interface Profile {
  id: number;
  page_name: string;
  username: string;
  profile_image_url: string | null;
  background_color: string | null;
  text_color: string | null;
  username_color: string | null;
  font_family: string | null;
  font_size: number | null;
  text_alignment: string | null;
  show_verified_badge: boolean;
  verified_attested_at: string | null;
  badge_will_render: boolean;
  default_duration_seconds: number;
  video_width: number;
  video_height: number;
  default_music_id: number | null;
  default_template_id: number | null;
  style_profile_id: number | null;
  auto_render_on_approval: boolean;
  auto_publish: boolean;
  last_generation_params: GenerationParams | null;
}

export interface GenerationParams {
  count: number;
  category: string;
  target_audience: string;
  tone: string;
  word_count: number;
  language: string;
  emotional_intensity: "low" | "medium" | "high";
  extra_instructions: string;
}

export interface Category { id: number; name: string; description: string | null; is_builtin: boolean; post_count: number }

export interface MusicTrack {
  id: number;
  name: string;
  url: string;
  original_filename: string;
  duration_seconds: number;
  license_note: string | null;
  rights_confirmed: boolean;
  volume: number;
  fade_in_seconds: number;
  fade_out_seconds: number;
  start_offset_seconds: number;
  created_at: string;
}

export type TemplateSettings = Record<string, string | number | boolean>;

export interface Template {
  id: number;
  name: string;
  kind: string;
  is_default: boolean;
  settings: TemplateSettings;
  effective_settings: TemplateSettings;
  updated_at: string;
}

export interface Screenshot {
  id: number;
  url: string;
  original_filename: string;
  width: number;
  height: number;
  style_profile_id: number | null;
  created_at: string;
}

export interface StyleProfile {
  id: number;
  name: string;
  properties: Record<string, unknown>;
  analysis: Record<string, unknown> | null;
  model: string | null;
  manually_edited: boolean;
  screenshot_ids: number[];
  created_at: string;
}

export interface Account {
  id: number;
  provider: string;
  page_id: string;
  name: string;
  tasks: string[] | null;
  is_active: boolean;
  last_error: string | null;
  connected_at: string;
}

export interface MetricsSnapshot {
  id: number;
  collected_at: string;
  views: number | null;
  reach: number | null;
  reactions: number | null;
  comments: number | null;
  shares: number | null;
  avg_watch_time_ms: number | null;
  total_watch_time_ms: number | null;
  retention: Record<string, number> | null;
  unavailable: string[];
  errors: Record<string, string> | null;
}

export interface Publication {
  id: number;
  video_id: number;
  account_id: number;
  account_name: string | null;
  publish_type: "reel" | "video";
  status: "uploading" | "processing" | "scheduled" | "published" | "failed";
  caption: string;
  platform_video_id: string | null;
  platform_post_id: string | null;
  permalink: string | null;
  scheduled_for: string | null;
  published_at: string | null;
  error: string | null;
  created_at: string;
  post_title: string | null;
  thumbnail_url: string | null;
  latest_metrics: MetricsSnapshot | null;
  history?: MetricsSnapshot[];
}

export interface SystemStatus {
  claude: { configured: boolean; auth: "api_key" | "sign_in" | null; model: string; effort: string; fallbacks: string };
  meta: { oauth_configured: boolean; graph_version: string; redirect_uri: string };
  ffmpeg: boolean;
  ffprobe: boolean;
  database: string;
  worker_in_process: boolean;
}
