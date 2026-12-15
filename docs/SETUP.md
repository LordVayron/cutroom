# Setup and troubleshooting

Requires Git, Python 3.10+, and Docker with Compose v2. Docker Desktop is suitable
for Windows/macOS; Docker Engine works on Linux. Allow disk for sources, audio,
clips, and caches. Internet is needed for builds, YouTube, and provider calls.
Global Node, FFmpeg, PostgreSQL, and Redis are not needed with Docker.

## Start

Clone into a new folder, read AGENTS.md, then:

~~~bash
python scripts/install.py --check
python scripts/install.py --start
~~~

Use python3 or py -3 where appropriate. The installer never installs system
dependencies, overwrites .env, or deletes data. Add --no-browser for terminal use.
Manual equivalent: copy .env.example to .env only if none exists, then run
docker compose up -d --build.

Enter OPENAI_API_KEY locally for uploads/transcription and AI ranking. Use an
account-supported OPENAI_SCORING_MODEL; historical labels may not be available.
No provider key is needed for startup/health checks.
API docs: http://localhost:8000/docs; health: http://localhost:8000/health;
website: http://localhost:3000. API startup runs migrations.

## Agent verification

Check docker compose ps and both HTTP endpoints, then confirm the empty library.
With authorized media/credentials: ingest, rank, render, inspect, approve, export.
Review actual sync, captions/language/safety, framing, and duration. Separate
setup checks from media/provider-dependent checks in the final report.

Windows users may run scripts/Start-VideoClipFactory.ps1 to reopen the app and
start Docker Desktop. Personal Start Menu shortcuts are not distributed.

## Troubleshooting

- Docker unavailable: start Desktop/Engine; repeat --check.
- Ports occupied: identify the existing service first. Defaults are loopback
  3000/8000. API URL and CORS must match any changed ports.
- No transcript: use permitted captioned sources or configure transcription.
- Model inaccessible: choose an accessible model; refresh API/worker environments.
- Old rendered file: rerender after renderer-version changes.
- Cut-aware tracking uses renderer v30, layout cache v8 and tracking cache v5. Existing files are
  preserved; explicitly rerender a clip to see the new cut alignment. The first
  tracking pass decodes its source range before computing shot-local targets.
- Slow processing: CPU tracking/layout, decoding, and encoding take time.
- Render progress shows real stages and encoding percent; final checks follow
  encoding, so 100% encoding does not yet mean the clip is ready.
- Background preparation uses one idle worker slot, not simultaneous encoders.
  Set BACKGROUND_RENDER_COUNT=0 locally to disable it (default 2, capped at 2).
  BACKGROUND_MIN_FREE_GB defaults to 10 for speculative queueing. Recreate API/worker
  containers after environment changes; no volumes need to be removed.
- Build/dev conflict: stop web before production builds, then restart web.
- Database failure: inspect migration logs privately, never remove volumes as a fix.

Before updates, privately back up .env, storage, and database volumes.
Review changes, then git pull --ff-only and docker compose up -d --build.
Use docker compose stop to stop. Never use docker compose down -v for shutdown.

## Podcast processing

Back up PostgreSQL before upgrading. Migration 0019 adds audience results.
No new provider key is required for local scoring or CSV import. Each link
runs its own pipeline and may incur provider charges under the configured settings.

The worker probes H.264 NVENC with a test frame and caches completed checks.\nA timed-out probe retries on the next render. Hardware
encoding requires a compatible GPU and encoder visible inside the worker.
If unavailable or encoding fails, the worker uses libx264. Restart the worker
after changing device access. Layout analysis and audio processing use CPU.

## Optional speaker analysis

For Linux x86-64 Docker images, run `python scripts/prepare_speakers.py`
from the checkout, then rebuild the API and worker with the updated requirements.
The helper downloads checksum-pinned WeSpeaker and Silero VAD weights to
`storage/voice-models/`. Review the applicable model terms before distribution.
The weights are excluded from Git. Without them visual tracking remains available.
No audio leaves the computer for this step.

Model sources include [sherpa-onnx speaker recognition](https://github.com/k2-fsa/sherpa-onnx/releases/tag/speaker-recongition-models)
and [Silero VAD](https://github.com/snakers4/silero-vad/tree/v5.1).

Compose builds the editor once and serves the standalone bundle on port 3000.
Stop web before production builds. After code updates run
`docker compose stop web` followed by `docker compose up -d --build`.
For live frontend development, stop the Compose web service and run
`npm ci` and `npm run dev` in apps/web. Restart the API and worker after backend edits.

## Optional Buffer metrics

Apply migration 0021 after backing up the database. For personal workflows,
set BUFFER_API_KEY in your local .env using a personal Buffer API key.
Recreate the API with `docker compose up -d --no-deps api`. Keep the key
out of the browser, source control and support messages.

Open Buffer performance, select an approved cut, and enter the 24-character
Buffer post ID of its published counterpart on the same platform. Confirm
the match yourself. The app sends only the ID in a read-only query with
authorization. Disconnect removes the local association and its counts.
After three eligible results with at least 100 views each (or separately
100 impressions each), engagement can inform future rankings. Missing counts
are excluded. [Buffer metrics documentation](https://developers.buffer.com/examples/get-post-metrics.html).

### Windows launcher

The launcher opens localhost in the browser and checks readiness over IPv4.
It skips Compose startup when the API and editor respond, all five services
are running and the local configuration file sizes and timestamps are unchanged.
Use `scripts/Start-VideoClipFactory.ps1 -ForceRefresh` after changing shell
variables or replacing configuration files while preserving their metadata.
