"use client";

import type { Clip } from "@/lib/api";

const stages: Record<string, string> = {
  queued: "Waiting for the render worker",
  layout: "Analyzing the scene layout",
  tracking: "Following the speaker",
  silence: "Finding pauses to tighten",
  captions: "Preparing your captions",
  encoding: "Creating your video",
  checking: "Checking the finished clip",
  done: "Ready to review",
};

export function RenderProgress({ clip }: { clip: Clip }) {
  const progress = clip.render_progress;
  if (!progress || progress.stage === "done") return null;
  const stage = progress.state === "pending" ? "queued" : progress.stage;
  const percent = stage === "encoding" && progress.encoding_percent != null
    ? Math.max(0, Math.min(100, Math.round(progress.encoding_percent))) : null;
  return <section className="render-telemetry" aria-label="Render progress" aria-live="polite">
    <div className="render-telemetry-heading"><span className="render-orbit" aria-hidden="true">✳</span><div>
      <small>{progress.background ? "Preparing ahead" : "In the cutting room"} · Clip {clip.rank}</small>
      <strong>{stages[stage] ?? "Preparing your clip"}</strong>
    </div>{percent !== null && <b>{percent}%</b>}</div>
    <div className={"render-track " + (percent === null ? "indeterminate" : "")}
      role="progressbar" aria-label={percent === null ? stages[stage] : "Video encoding"}
      aria-valuenow={percent ?? undefined} aria-valuemin={0} aria-valuemax={100}>
      <i style={percent !== null ? { width: `${percent}%` } : undefined} />
    </div>
    <p>{percent === null
      ? "Real processing stages. Your clip is ready only after the final checks."
      : "Encoding progress · quality checks follow. You can browse other clips while you wait."}</p>
    <div className="render-stage-list" aria-hidden="true"><span>Prepare</span><span>Encode</span><span>Check</span></div>
  </section>;
}
