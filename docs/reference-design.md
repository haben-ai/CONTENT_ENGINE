# Reference design: placeholder

The reference screenshot mentioned in the product brief was **not available in the repository**.

## What the default template is based on

Only these properties, all stated in the brief:

- Pure black background.
- Circular profile picture near the top.
- Page name in bold white text, with the username underneath in grey italic text.
- Optional blue verification badge, shown only if the page owner confirms the Page is verified by Meta.
- Large white body text, left-aligned, in multiple paragraphs with generous vertical spacing.
- Static visual for the whole video, with background music. No B-roll, scenes, avatars or transitions.

Exact sizes, margins, font family and colours of the original were **not** established. The defaults in
`backend/app/services/templates.py` (`SOCIAL_POST_DEFAULTS`) are neutral starting values, not measurements.

## How to apply the real reference

1. Open **Reference Library** and upload one or more screenshots of the reference post.
2. Select them and click **Analyse with Claude**. Claude measures colours, typography, sizes, spacing and
   alignment, and lists anything it was unsure about.
3. Review and correct the extracted values, save, then click **Apply to template**.
4. Fine-tune in **Templates** with the live preview.

A screenshot does not establish video duration, music or motion. Set those in Settings, the Music Library,
or per render.
