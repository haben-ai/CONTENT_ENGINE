# Content Factory

Turns original text into branded, music-backed vertical videos for a Facebook Page, at batch scale.

```
reference screenshots ─► Claude vision style analysis ─► reusable style profile / template
Claude writes posts ─► you review & approve ─► HTML template ─► Playwright PNG ─► FFmpeg MP4 (+ music)
  ─► quality checks ─► you approve the video ─► Meta Graph API (Reels, now or scheduled) ─► analytics
```

Every step is a persistent job: a failed render can be retried without regenerating text, and a failed
publish leaves the rendered MP4 in place. Without Facebook credentials, the app still works end to end
through MP4 download.

## Stack

| Layer | Tech |
|---|---|
| Frontend | React 19, TypeScript, Tailwind CSS 4, TanStack Query, Vite |
| Backend | Python 3.12, FastAPI, Pydantic, SQLAlchemy 2, Alembic |
| Database | PostgreSQL (Docker Compose), SQLite for zero-setup local use |
| LLM | **Claude only**, via the official `anthropic` Python SDK |
| Rendering | Jinja HTML/CSS template → Playwright (Chromium) PNG → FFmpeg H.264/AAC MP4 |
| Publishing | Meta Graph API (Facebook Login, Reels upload, video insights) |
| Jobs | Database-backed queue (`workflow_jobs`) with an in-process or standalone worker; no Redis needed |

## Quick start (local, SQLite)

Requirements: Python 3.12+, Node 20+, FFmpeg (`brew install ffmpeg` / `apt install ffmpeg`).

```bash
cp .env.example .env              # set SECRET_KEY (and ANTHROPIC_API_KEY, or run `ant auth login`)

# backend
cd backend
python3.12 -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
python -m playwright install chromium
uvicorn app.main:app --reload --port 8000     # applies migrations, starts the job worker

# frontend (second terminal)
cd frontend
npm install
npm run dev                                   # http://localhost:5173
```

Data (SQLite DB and media) goes to `backend/data/` by default (git-ignored).

## Docker Compose (PostgreSQL)

```bash
cp .env.example .env    # set ANTHROPIC_API_KEY and SECRET_KEY
docker compose up --build
# open http://localhost:8000
```

This runs `db` (PostgreSQL 16), `api` (FastAPI, which also serves the built UI, and applies migrations) and
`worker` (`python -m app.worker`, which renders, publishes and collects analytics). Media lives in the `media`
volume shared by `api` and `worker`.

## Configuration

All configuration is in environment variables; see [`.env.example`](.env.example). Highlights:

- Claude credentials (required for style analysis and writing), either of:
  - **Sign in** with your Claude Console account: `brew install anthropics/tap/ant` then `ant auth login`.
    The backend picks the sign-in up automatically, with no key and no restart. Usage is billed to the Console
    organization you pick; a claude.ai/Claude Code subscription does not cover API usage.
  - or `ANTHROPIC_API_KEY` in `.env` (a key from platform.claude.com), which takes precedence over the sign-in.
- Model: `CLAUDE_MODEL` (default `claude-opus-5-5`)
  and `CLAUDE_EFFORT` (default `medium`) are configurable; nothing hard-codes the model.
- `CLAUDE_FALLBACKS=default` turns on Anthropic's server-side refusal fallback (beta
  `server-side-fallback-2026-07-01`). If Claude declines a request, the API retries it on a fallback model
  inside the same call. Set `off` to disable it.
- `SECRET_KEY`: encrypts stored Facebook Page tokens (Fernet) and signs OAuth state. Changing it
  invalidates stored tokens, which means reconnecting the Page.
- `DATABASE_URL`: SQLite by default, `postgresql+psycopg://…` for PostgreSQL.

## Using it

1. **Settings**: page name, username, profile picture, brand overrides, default duration/resolution/music/template.
   The verification badge renders only after you confirm the Page is verified by Meta.
2. **Reference Library**: upload screenshots of the reference design and click *Analyse with Claude*.
   The result is a structured JSON style profile (colours, typography, sizes in px at 1080 wide, spacing,
   alignment, composition, plus any properties Claude was unsure about). Edit it, then *Apply to template*.
   Identical screenshot sets are never analysed twice.
   *No reference screenshot ships with this repository.* Until you upload one, the default template follows
   only the documented format: black background, circular avatar, bold white page name, grey italic username,
   large left-aligned white text. See [docs/reference-design.md](docs/reference-design.md).
3. **Templates**: fine-tune font, sizes, line height, paragraph spacing, margins, avatar size and header
   spacing with a live preview. Body text auto-fits: the template picks the largest size between max and min at
   which the post fits. Text that cannot fit even at the minimum fails the render's quality check instead of
   being cut off.
4. **Music Library**: upload MP3/WAV you own or have a licence for (confirmation required). Set volume,
   fade in/out and start offset per track, and pick a default.
5. **Content Studio** (main workspace): choose category, audience, tone, length, language and intensity,
   then generate up to 50 posts. Claude returns validated JSON (title, category, paragraphs, caption, hashtags);
   full text and reading time are computed server-side. Edit, approve, reject, regenerate, *Improve* with an
   instruction, regenerate the caption, or ask for a quality review. Select approved posts, then *Render*:
   use one track for all, rotate through several tracks, the default, or silence. *Repeat last batch* reruns
   generation with the saved settings.
6. **Video Library**: play, download, approve/reject, or re-render with different music/duration/volume/fades.
   Re-rendering never regenerates text.
7. **Publishing**: connect a Page, then publish approved videos as Reels (or standard Page videos) now or on a
   schedule (10 min to 29 days ahead, optionally spaced N hours apart).
8. **Analytics**: views, reach, reactions, comments, shares and watch time from the Graph API. Metrics the API
   doesn't return are stored as `NULL` and shown as *n/a*. Nothing is estimated. Snapshots are collected every
   `ANALYTICS_REFRESH_HOURS` and kept for trends.

Optional automation (Settings): *render automatically on approval*, and *publish automatically after a
successful render*. Both are off by default. Auto-publish skips the manual video approval, so it only acts
because you turned it on.

## Facebook setup

The Meta integration is implemented against the official Graph API endpoints and tested against a mocked
Graph API. **It has not been exercised against a live Facebook Page in this repository's test suite.**

1. Create an app at <https://developers.facebook.com/> (type *Business*) and add **Facebook Login for Business**.
2. Add `http://localhost:8000/api/publishing/facebook/oauth/callback` (or your deployed URL) as a valid OAuth
   redirect URI, and set the same value as `META_REDIRECT_URI`.
3. Request the permissions `pages_show_list`, `pages_read_engagement`, `pages_manage_posts`, `read_insights`.
   In development mode they work for app admins/testers; other users need App Review.
4. Put `META_APP_ID` and `META_APP_SECRET` in `.env`, restart, and click *Connect with Facebook*.
   The app exchanges the code for a long-lived user token and stores each granted Page's token, encrypted
   server-side. Tokens are never sent to the browser.
5. Alternatively, use *Use a Page token* to paste a Page token from a Business system user.

Publishing uses the Reels flow (`/{page-id}/video_reels` start → `rupload.facebook.com` upload → finish with
`video_state=PUBLISHED|SCHEDULED`), then polls `/{video-id}?fields=status`. Reels must be 3–90 s and vertical;
the render quality check warns when a video is outside those limits.

## Architecture

```
backend/app/
  main.py               FastAPI app, migrations on start-up, in-process worker, serves built UI
  worker.py             standalone worker entry point
  models.py             SQLAlchemy models (14 domain tables + llm_cache)
  api/                  routers: profile, references/styles, templates/preview, music, posts, videos,
                        jobs, publishing, analytics, system/dashboard; serializers.py
  services/
    claude.py           the only Claude gateway: structured outputs, validation + retry, cache, fallbacks
    style.py            screenshot -> StyleProfile (vision), style -> template settings
    content.py          writing, rewriting, captions, review, dedupe, reading time
    templates.py        template registry + settings resolution (kind defaults < template < brand)
    renderer.py         Playwright HTML -> PNG (browser reused per worker thread)
    video.py            FFmpeg command builder, encoder with progress, ffprobe quality checks
    production.py       render pipeline orchestration and output file management
    facebook.py         Graph API client      publishing.py   publish/schedule workflow
    analytics.py        metric collection & parsing        jobs.py / handlers.py   persistent jobs
    storage.py          media paths (all relative to MEDIA_ROOT, no escapes)
  templates/social_post.html.j2   the reference-format template, with auto-fit script
frontend/src/pages/     Dashboard, References, Studio, Templates, MusicLibrary, VideoLibrary,
                        Publishing, Analytics, Settings
```

**Adding a template:** create `backend/app/templates/<name>.html.j2` (it must set `window.__fit` when layout
is done), register it in `TEMPLATE_KINDS` in `services/templates.py` with its default settings, and create a
template of that `kind` via the API or UI.

**Claude usage and cost control.** All calls go through `ClaudeService.structured()`: JSON-schema structured
output, Pydantic validation, and up to `CLAUDE_VALIDATION_RETRIES` retries with the error fed back. Style
analysis is cached by screenshot hash. Captions, rewrites and reviews are cached by request hash (`llm_cache`).
Generation is never cached, because each batch should be new; recent post openings are sent so Claude avoids
repeating them, and duplicate posts are dropped by content hash. Jobs that need Claude are not auto-retried by
the queue, to avoid paying twice.

**Files.** Each render writes `frame.png`, `video.mp4` and `thumb.jpg` to its own directory. Re-renders delete
the previous output. *Settings → Clean up* removes orphaned directories and the files of rejected,
unpublished videos (with a dry run first). Paths outside `MEDIA_ROOT` are refused.

## Tests

```bash
cd backend && pytest                    # 31 tests: API, Claude service (fake client), real Playwright+FFmpeg
                                        # renders, Graph API (mock transport), jobs, migrations-vs-models
TEST_DATABASE_URL=postgresql+psycopg:///some_throwaway_db pytest   # same suite on PostgreSQL
cd frontend && npm test && npm run typecheck && npm run build
```

Render tests are skipped automatically if FFmpeg or Playwright Chromium is missing.

## Security notes

- This is a single-user tool with no login. Run it on your machine or behind your own authentication;
  don't expose it to the internet as-is.
- Secrets live only in `.env`, which is git-ignored. Facebook tokens are encrypted at rest and never returned
  by the API.
- Uploaded music must be content you own or are licensed to use; the app records your confirmation and licence note.
