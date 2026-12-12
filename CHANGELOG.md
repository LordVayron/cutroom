# Changelog

## 0.2.0 — Unreleased

- Start from a video link, inherit the episode title and review source footage before rendering.
- Score variable-duration passages, favor answers and clean endings, and filter repeated stories.
- Keep editorial selections when fewer strong moments are available than requested.

### Fixed

- Allow brand folders to be created without a watermark and label the upload as optional.

## 0.1.1 — 2026-10-23

### Fixed

- Compute independent speaker crops at decoded camera cuts instead of carrying
  the previous shot's crop and motion evidence into a new take.
- Compact constant crop runs and balance conditions to avoid FFmpeg parser-depth
  failures on long clips and dense edits.
- Bump renderer to v22 and tracking cache to v3; add synthetic frame-clock,
  short-shot, cache-invalidation, and expression-depth regression tests.

## Unreleased

### Repository safety

- Reject internal design-generation records and conversational attribution in
  documentation, with regression coverage that preserves product terminology.
- Ignore source media, compressed archives, and additional backup/database files.
- Reject those files in repository policy checks, with ignore-rule regressions.
- Align the published release heading with its release date.

### CI

- Validate new commits for credential patterns, personal paths, restricted files,
  PR metadata, and changelog coverage before source changes are merged.
- Add policy regression tests and release-scope guidance for contributions.

## Publishing calendar removed — 2026-10-20

- Removed the Calendar button, scheduling dialog, client methods, and scheduling routes.
- Preserved historical records, approvals, rendering, and MP4 export.
- Refreshed demo screenshots and documentation to reflect the removal.

## Product website — 2026-10-19

- Implemented the editorial layout as responsive HTML/CSS.
- Explained the time spent finding, reframing, and captioning clips; added setup,
  product workflow, Director Mode, branding, feature details, and truthful FAQs.
- Replaced private episode captures with real UI screenshots using synthetic data.
- GitHub download CTAs, separate public website repository, Vercel deployment.

## 2026-10-19 — Public-source preparation

Refresh documentation, setup, feature status, security, and agent instructions.
Add a portable setup helper and MIT license. Prepare clean public source
without private screenshots/data/history. Keep landing implementation paused.

## Consolidated implementation

- Clip count, previous-range memory, rare series, and 120-second maximum.
- Captions: language, cleanup, word timing, style/font/color/size/phrase controls.
- Stabilized tracking, verified Duo, scene maps, v19 filled automatic fallback.
- Shared-clock silence tightening and timing regressions.
- Director controls, logos, shared visual defaults, quality inspection, caches.
- Brands/inheritance, per-film overrides, archive/restore, soft removal, overflow menus.
- Hook suggestions, taste feedback, duplicate ideas, calendar platforms and queue.
- Remove manual analytics and Cover Designer UI / ordinary cover generation.
- Plum/ivory/sage redesign and private landing-design concepts.

This is a consolidated product record, not a claim of completed external publishing.
