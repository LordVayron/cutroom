# Architecture and current implementation

See FEATURES.md for the release status and SETUP.md for installation.

## First vertical slice

`source + requested count -> real captions -> ranked clips -> render -> quality check -> export (optional approval)`

The API owns durable state. The worker owns side effects. The browser never advances processing state directly.

## Project states

| State | Owner | Meaning |
| --- | --- | --- |
| `queued` | API | Source accepted and ingest job committed |
| `ingesting` | worker | Source is being copied or downloaded |
| `transcribing` | worker | Timed transcript is being produced |
| `scoring` | worker | Candidate windows are ranked |
| `ready` | worker | Ranked candidates are available |
| `rendering` | worker | A selected candidate is being rendered |
| `review` | worker | MP4 is available for review |
| `approved` | API | Human approved the rendered asset |
| `failed` | worker | Retry budget was exhausted |

Transitions are checked in `app/domain.py`; invalid transitions fail closed.
Failed jobs can be manually requeued through `POST /api/projects/{id}/retry`; this resets the bounded attempt counter while preserving the same idempotency key and job record.
Validation failures such as a source shorter than 30 seconds are marked non-retryable, so automatic retries do not repeat work that cannot succeed.
Re-analysis runs from the stored transcript. Every clip generation remains in PostgreSQL, while only the current generation is returned to the cutting room. All prior time ranges are hard exclusions, with a three-second guard band, so later generations cannot repeat or overlap earlier work.

## Queue and idempotency

PostgreSQL is the durable job source; Redis only wakes an idle worker. The stable key is `<kind>:<project_id>:<clip_id-or-source>` and has a database uniqueness constraint, so simultaneous duplicate requests converge on one job. A worker claims with `FOR UPDATE SKIP LOCKED`, renews a fenced lease while work is active, and can reclaim an expired lease after a crash. Failures increment `attempt`, store the error, and requeue with exponential delay until `WORKER_MAX_RETRIES` is reached.

Render jobs are also keyed by renderer version. Render-all uses one generation-and-version-scoped job and keeps the project in `rendering` until every current clip has a current-version file. Completed current-version clips are skipped on retry; older renders are regenerated without losing an existing approval.

## Provider seams

`TranscriptProvider` and `ClipRanker` are small protocol contracts. YouTube sources preserve JSON3 word offsets while removing speaker-control marks and overlapping rolling-caption repeats. Local uploads are split into ten-minute mono audio chunks and request word- and segment-level speech timestamps. Word timings are stored with each readable transcript passage, so ranking still operates on complete ideas while rendering uses the precise speech timeline. Analysis cache v6 uses timed passages spanning 18–55 seconds for ordinary clips.
It favors sentence endings and pauses near 35 seconds, avoids gaps over four seconds,
and filters explicit sponsor cues. Sol can select fewer candidates than requested.
A second similarity pass suppresses close repeats within a batch, exempting series parts.
No provider is required for deterministic selection from usable captions. If Sol is unavailable, the deterministic shortlist remains usable; uploads fail clearly when no transcription credential is configured rather than inventing transcript text.

Long series candidates are evaluated separately and are deliberately rare: Sol may select at most one compelling sustained scene per analysis and split it into three or four transcript-aligned parts. Every part counts against the requested clip total.

Long single-clip candidates are another deliberate exception. Sol may keep at most two unusually strong moments over 60 seconds intact in a large selection (one when fewer than ten clips were requested). Every individual clip has a hard 120-second ceiling; ordinary candidates remain capped at 55 seconds.

The renderer samples short frame bursts with OpenCV's frontal-face and profile-face detectors, using upper-body detection only as a fallback. When multiple people are visible, lower-face motion relative to the rest of each face identifies the likely active speaker; weak or ambiguous evidence stays with the confirmed speaker. Duplicate detections are removed, a new target must win twice, and the crop holds flat before making one eased 450 ms move. A detected camera cut resets the identity lock and snaps to the framing of the new shot instead of panning through it. Missing detections preserve the last stable framing; a centered frame is used only when no person is detected anywhere in the clip.

Every render builds an ASS subtitle track from the clip's word timeline. The project's source settings persist a Clean, Pulse, or Kinetic motion treatment, one of three bundled FFmpeg-safe typefaces, and a validated hex accent color. Phrase length changes with the motion level, and each event begins and ends on the source word timestamps with one active word highlighted. Sources without word metadata use a bounded per-cue estimate rather than stretching words across a multi-sentence passage.

## Removed publishing calendar

Calendar UI, client scheduling methods, and schedule-writing routes were removed.
Existing `publication_schedules` rows and the read-only legacy response field
remain for compatibility. No migration drops data, and no scheduler or social
delivery runs. Approved clips can still be exported as MP4s.

## Current rendering and editing contracts

Renderer v32 retains the decoded-frame cut prepass over the clip range. Each shot runs
the existing face/profile/body observations, speaker selector, and crop stabilizer
independently. The composed expression switches at the new shot's first decoded
frame instead of an approximate midpoint between tracking samples. Motion windows
stop at the shot boundary. Constant crop runs are compacted and conditional
selectors are balanced to bound FFmpeg parser depth without altering crop timing
or easing. Speaker-tracking cache v6 invalidates the older map;
compatible existing exports remain playable until explicitly rerendered.

Layout cache v8 combines frontal and profile detections per shot. Edge-to-edge
grids require supported seams and a distinct face in each cell. Motion selects
two panes after verification. Shared-camera pairs require at least three samples
and simultaneous detections in 80% of the shot. Stable, separate head envelopes
must fit the platform-specific pane bounds. Moving pairs and wider groups retain
the shared view over blur. Other uncertain shots use a filled crop. Full frame is an
explicit source-preserving override over a blurred source backdrop. Three-pane
composition is not implemented. Visual heuristics do not guarantee speaker identity.

Silence ranges drive both video and audio trims, then concatenation. Captions use
the same retained timeline. Source-language caption selection, word timestamps,
caption cleanup, platform-safe margins, style/font/color/size/phrase controls,
and PNG watermark placement all feed the renderer.

Director Mode stores per-clip trims, text corrections, framing, and visual settings.
Apply to all shares visual defaults without overwriting other clips' cuts or
individual text corrections. Existing renders require rerendering after changes.

Brand folders supply initial platform/caption/watermark defaults. The new-film
form may explicitly override caption defaults. Projects preserve their watermark
file reference when a folder is soft-deleted and its films become unfiled.
Archive hides/restores items; Delete is soft removal retaining files/history.

Transcript, ranking, speaker tracking, and layout caches include relevant source,
range, model/settings, or version identity. Renderer versions invalidate stale MP4s.
Ranking blends bounded title-token preferences with transcript cues and an
episode map of up to 24 topic blocks. Approved revision completion rates are
compared with their cohort mean, shrunk toward zero by 100 pseudo-views.
Differences of at least eight percentage points contribute weighted votes.
These associations cannot establish why viewers left. Quality reports assist review rather than guarantee correctness.

The Cover Designer UI and ordinary cover-generation calls were removed. Legacy
cover schema/routes remain. Migration 0019 stores imported results by clip and edit revision. Publishing and calendar scheduling are unavailable.

## Distribution boundary

Public source is exported from an allowlist into a new Git repository, excluding
personal media/captures, environment secrets, design records, and local history.
The private backup preserves source history, not storage or Docker volumes.
The portable installer copies a blank-key environment template only if absent
and verifies five running services plus API/web HTTP readiness. It does not claim
provider/media-dependent functionality was tested.

## Render responsiveness (v20)

Migration 0018 adds jobs.priority and jobs.progress. API/worker own telemetry;
the browser polls stages and actual FFmpeg output-time percentage during encoding.
Other stages stay indeterminate. Progress stores stage timings for diagnosis.
Layout is passed into the renderer instead of requested again, and single scenes
reuse their identical base crop instead of adding redundant scale/overlay filters.
The encoder, CRF, resolution, speech timeline, captions, and branding are unchanged.

Explicit renders have priority 10, normal work 0, speculative neighbors -10.
After a successful explicit render, at most two eligible top-ranked clips are
queued. PostgreSQL advisory claim locking plus live leases bound execution to one
job across workers. Background work yields at preparation/encoding checkpoints
when foreground work arrives; a long analysis step is not instantaneously preempted.
Yielding does not consume retries or fail the project. Background failures preserve
project approval. Disk-space checks suppress new speculative queueing below the
configured threshold. Speculative jobs do not recursively enqueue more clips.

Progress updates require a valid token and live lease. Work files are token-named;
quality checks run on the private work file before publication. A locked,
lease/revision-checked transaction publishes the media and pointer. Changed edits,
old generations, or lost leases cannot replace the visible MP4. Interrupted work
files are not automatically purged. Compatible v19 exports remain accessible;
explicit rerenders use v20, and edits continue to invalidate the prior output.

## Audience learning

The API checks up to five linked revisions every ten minutes when configured.
Only active approved revisions due after 24 hours are refreshed. Errors preserve
the last counts and exclude failed reads from ranking. Relative engagement compares
reactions plus comments per view or impression within separate brand, platform
and denominator groups. CSV completion remains independent.

## Deferred work

- Composio and social account authorization
- external platform publishing state machines
- multi-tenant authentication and billing

Those systems must consume the approved export contract rather than reach into worker storage.

## Local cutaway media

The media library stores normalized silent MP4s and license metadata under
the storage root in broll/. A content digest includes tags and rights notes.
Each opted-in project stores its chosen records in cutaways.json. Derived
editions inherit that selection unless a new selection replaces it. Matching
uses retained word timestamps when available, otherwise transcript intervals.
The composition runs after audio/video concatenation and before branding and
captions. Local-only mode performs no external media search.

## Manual timeline

Migration 0020 stores nullable JSON text in clips.timeline. Nonempty decisions
form a validated, contiguous partition of the source trim. Skipped sections
are excluded from the audio/video concat graph. Retained sections control
framing on the source clock, gain before mastering and independently timed
caption phrases before the final overlay. A manual section suppresses any
overlapping B-roll when its camera has been pinned. The Director client sends
the edit revision with saves. A row lock serializes concurrent saves and stale
edits receive a conflict response. Derived editions retain the source timeline.

## Clip-level voice analysis

Silero speech detection isolates utterances from 16 kHz mono audio. WeSpeaker
represents each utterance or overlapping window as a vector. Average-link
cosine clustering assigns labels before camera decisions. Only relative turn
times and clip-local speaker numbers enter the layout cache. Voice vectors and
pane descriptors stay in memory. Multi-camera grids pool visible speech votes
by label and can recognize a previously seen pane after reordering. Single
crops use shot-local positions only. These votes never override manual framing.

## Optional Commons discovery

The stock.json project marker enables worker-side matching. The worker sends
at most two preset topic searches per cut and checks the title, URL hosts,
container, dimensions, size, restrictions and CC0 license metadata. Redirects
are disabled. Stock footage is normalized without audio into the local library.
Positive and negative search results are reused for a day. The renderer records
only surviving insert timestamps and source pages in the quality report.
Reinspection preserves this provenance. A missing or conflicting license fails
closed. Metadata is not a warranty of third-party permissions.

References include the [Commons search guide](https://commons.wikimedia.org/wiki/Help:Searching),
[MediaWiki image metadata](https://www.mediawiki.org/wiki/API:Imageinfo) and
[CC0 deed](https://creativecommons.org/publicdomain/zero/1.0/).
