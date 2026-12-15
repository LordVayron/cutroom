# Current feature status

Local 0.11.0 candidate. Paste a supported video URL and select Create clips.
A blank title uses video metadata or the upload filename. Open Episode title & styling
to override the defaults. Brand PNGs are optional. Review original footage with
Previous and Next before rendering. Source playback depends on browser codec support.
Only rendered previews include the final crop, edits, captions and watermark.

## Available

- Director Mode offers up to three different opening styles from the actual
  transcript. Preview a line and save the new start only if it fits.
- Factory mode prioritizes the first preview from each queued episode. It
  favors standalone passages over promotions and repetitive excerpts. A sole
  weak candidate remains available for review. Brand history is isolated.
- Renderer v32 uses sustained voice and face evidence to bring a camera
  handoff forward within the same shot. Existing renders remain available.


- Automatic B-roll → Find CC0 footage automatically enables Wikimedia Commons
  searches for this batch. Existing clips can create a separate stock version.
  Searches use a fixed list of generic visual topics matched locally against
  English and Spanish speech. No transcript, title, link or custom query goes
  to Commons. The provider can see the selected topic and network address.
  A local match takes priority. Missing or unavailable stock leaves the camera
  shot intact. Review source links and third-party rights before publishing.
  Derived styles and platform editions inherit the setting. Creating a
  local-only B-roll cut replaces it with the selected media.

- With voice models enabled, open Director Mode → Video → Speaker turns.
  Select a time to hear that turn. Labels restart in each clip and follow
  recurring voices across shots. These are estimates, particularly with music,
  overlapping speech, short interjections or very similar voices.
  Multi-person framing uses voice and mouth activity together. A camera cut
  resets seat coordinates. Use Timeline to correct an individual section.

- Open Director Mode → Timeline. Click the waveform or type an absolute source
  time in seconds. Split at each end of a passage, select it and choose Cut
  section. Drag dividers or use their arrow keys to adjust by 10 ms. Zoom up
  to 16× for fine edits. Undo and redo apply to section changes in this session.
- Each section has independent framing, gain, mute, subtitle position, visibility
  and timing. An explicit camera choice takes priority over B-roll. The preview
  skips removed sections. Check the rendered result for final timing, positive
  gain, loudness normalization and automated crops.
- Manual edits take over pause timing. Clear sections to restore silence
  tightening. Up to 40 sections are allowed, with at least 150 ms per section
  and three seconds of retained footage. Output cuts follow source frames.
  Applying a look to all clips leaves individual timelines in place.

- Create clips queues each selected moment for rendering and inspection.
  Clear Render and inspect every highlight to get a shortlist only.
  Explicit edits and renders take priority. Check free disk space before large
  batches. Publishing and approval remain separate.
- Try another editing style opens an independent Interview, Punchy or Wide cut
  and queues a render. Choosing the same style again reopens that version.
- Editorial notes show four transcript-based scores. Review possible later
  corrections before exporting. Scores do not predict views.
- Automatic pacing retains longer pauses after questions, exclamations and
  ellipses. The inspector flags edge proximity, suspected mismatches between
  speech and mouth movement, and blank frames. A mostly blank sample fails.
  Off-camera narration and slides can produce warnings.

- Enter up to ten distinct links, one per line. Repeated links in a submission
  count once. Each episode gets a separate job and status.
- Review highlights with transcript cues, possible retention issues and B-roll
  ideas. Audition another opening in Director Mode before saving the new trim.
  Suggestions alone do not change the video.
- Open Automatic B-roll during intake or on an existing cut. Upload an MP4 or MOV
  with tags that match words in the spoken language and a rights reference.
  Check permissions for the intended use. Cutroom records the confirmation but
  does not verify licenses. The first eight seconds are stored without audio.
  Choose up to 40 assets. A selection applies to all links in that submission.
  An existing cut gets a separate version. Where words match, the renderer uses
  up to three shots, spaced at least eight seconds apart. The first and final
  two seconds stay on camera. Silence edits can remove a potential match.
- Auto caption placement lifts text above the lower pane in confirmed stacks.
  Choose Top, Center or Bottom for a fixed position. Older clips keep their setting.
- Create a platform edition from an approved clip. The new project shares source
  media and copies transcript corrections. Render and approve it separately.
- Link an approved revision to a published Buffer post for daily read-only engagement updates.
- Download the audience CSV, fill in views and completed plays, then import it.
  Use cumulative counts. Reimporting replaces counts for that revision.
  Blank pairs are skipped and invalid rows block the entire import.
  Learning needs three approved clips on the same platform in the same folder
  with at least 100 views each. Unfiled projects form a separate group.

- In Director Mode, open Clip and choose Automatic. Select a scene time to check the
  source framing. The preview shows the source, and rendering applies the stack.
  Single speaker follows one participant. Full frame always preserves the group.
  Use Re-render with updated framing to refresh an older clip individually.

- Ingestion, timed transcripts, 1–20 clips, range memory, and duplicate-concept
  heuristics informed by approval/rejection feedback.
- Rare series and longer clips, capped at 120 seconds.
- Renderer v25: shared-camera pairs, protected group shots, grid detection, mouth tracking,
  shared layout input, and no redundant single-scene scale/overlay chains.
- Durable render-stage telemetry and real FFmpeg encoding percentage, not a fake
  overall-completion percentage. Preparation/checking remain indeterminate.
- Up to two top-ranked pending clips pre-render in an idle, low-priority queue;
  explicit requests are promoted, and active speculative encoding yields at progress
  checkpoints. One job runs at a time to avoid CPU/RAM contention.
- Manual Full frame preserves the image over a blurred video background.
- Shared-clock silence edits and language-aware, cleaned, word-timed captions.
- Clean/Pulse/Kinetic, fonts, colors, phrase length, size, and safe positioning.
- Director Mode trimming, script correction, framing, captions, logos, and
  shared visual settings (not unrelated clip cuts/corrections).
- Brand defaults/inheritance and per-film overrides; collapsible folders,
  three-dot actions, archive/restore, and soft removal.
- Batch rendering, inspection, human review/approval, and MP4 export.
- Transcript, analysis, layout, and tracking caches.
- Plum/ivory/sage UI and PNG wordmark.

## Removed or deferred

The publishing calendar, scheduling controls, and schedule-writing API routes
have been removed. Existing schedule records remain stored for compatibility;
there is no scheduling or publishing workflow. Approval and MP4 export remain.

Cover Designer UI and ordinary cover generation were removed; legacy routes,
schema fields, and tests remain. Manual entry was removed.

Composio/social OAuth, external posting, multi-account delivery, billing,
production auth/tenant isolation, and three-person stacks are not implemented.
The production product website is deployed separately at
https://cutroom-website-delta.vercel.app, with source in
https://github.com/LordVayron/cutroom-website. It uses actual UI captures with
synthetic demo data, not private episode screenshots. The editor still runs locally.

Tracking and inspection are heuristics, not guarantees. Duplicate detection is
not a universal multilingual semantic model. Caption timing varies by source.
Do not promise virality, restored resolution, perfect speakers, or live publishing.

Existing compatible v19 files remain playable/approvable/exportable. Edits still
invalidate their media; new requests use v32.

### Download and combine

Download current renders with passing or warning QC directly. Approval is optional
for downloads and still records brand preferences. Select up to 50 ready clips
from the episode for a ZIP with matching MP4 and TXT names. Merge two ready
clips in source order into one downloaded MP4. The join preserves the rendered
sections including any overlap, and does not create an editable project.
Social drafts combine the title, transcript excerpts and keywords locally on
request. Copy edits before switching clips. No publishing or provider call occurs.
New analyses weigh stakes, resolution and repeated phrases before final selection.
