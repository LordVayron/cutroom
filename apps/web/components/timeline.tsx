import { useEffect, useRef, useState } from "react";
import { api, type TimelineSpan } from "@/lib/api";
import { ms, section, splitAt } from "@/lib/timeline";

type Props = {
  project: string; clip: string; start: number; end: number; time: number;
  rows: TimelineSpan[]; seek: (at: number) => void; change: (rows: TimelineSpan[]) => void;
  undo: () => void; redo: () => void; canUndo: boolean; canRedo: boolean;
};

export function Timeline({ project, clip, start, end, time, rows, seek, change,
  undo, redo, canUndo, canRedo }: Props) {
  const [wave, setWave] = useState<number[] | null>(null);
  const [zoom, setZoom] = useState(1);
  const track = useRef<HTMLDivElement>(null);
  const [moving, setMoving] = useState<{ index: number; at: number } | null>(null);
  const spans = rows.length ? rows : [section(start, end)];
  const duration = end - start;
  const ratio = (t: number) => (t - start) / duration;
  const at = Math.min(end, Math.max(start, time));
  const index = at === end ? spans.length - 1 : Math.max(0, spans.findIndex((r) => r.end > at));
  const active = spans[index];
  const kept = spans.reduce((sum, row) => sum + (row.skip ? 0 : row.end - row.start), 0);
  const split = splitAt(spans, at);
  const update = (patch: Partial<TimelineSpan>) =>
    change(spans.map((row, i) => i === index ? { ...row, ...patch } : row));

  useEffect(() => {
    let cancelled = false;
    const timer = setTimeout(() => {
      void api.waveform(project, clip, start, end).then((data) => {
        if (!cancelled) setWave(data);
      }).catch(() => { if (!cancelled) setWave([]); });
    }, 250);
    return () => { cancelled = true; clearTimeout(timer); };
  }, [project, clip, start, end]);

  function pointer(x: number) {
    const rect = track.current!.getBoundingClientRect();
    return ms(start + duration * Math.max(0, Math.min(1, (x - rect.left) / rect.width)));
  }
  function bounded(i: number, t: number) {
    return ms(Math.max(spans[i-1].start + 0.15, Math.min(spans[i].end - 0.15, t)));
  }
  function move(i: number, t: number) {
    const boundary = bounded(i, t);
    change(spans.map((r, n) => n === i ? { ...r, start: boundary }
      : n === i-1 ? { ...r, end: boundary } : r));
    seek(boundary);
  }
  return <div className="director-panel-body edit-timeline">
    <div className="director-section-title"><span>Source timeline</span>
      <small>{rows.length ? kept.toFixed(3) + "s kept" : "Automatic pacing"}</small></div>
    <div className="edit-tools">
      <button type="button" disabled={!canUndo} onClick={undo}>Undo</button>
      <button type="button" disabled={!canRedo} onClick={redo}>Redo</button>
      <button type="button" disabled={zoom === 1} onClick={() => setZoom(zoom/2)}>Zoom out</button>
      <button type="button" disabled={zoom === 16} onClick={() => setZoom(zoom*2)}>Zoom in</button>
      <output>{zoom}×</output>
    </div>
    <div className="edit-scroll">
      <div ref={track} className="edit-track" style={{ width: zoom*100 + "%" }}
        onPointerDown={(e) => { e.currentTarget.setPointerCapture(e.pointerId); seek(pointer(e.clientX)); }}
        onPointerMove={(e) => { if (e.currentTarget.hasPointerCapture(e.pointerId)) seek(pointer(e.clientX)); }}>
        <svg viewBox="0 0 1200 100" preserveAspectRatio="none" aria-label="Source audio waveform">
          {wave && <path d={wave.map((v,i) => "M" + i + "," + (50 - v/2) + "v" + v).join("")} />}
        </svg>
        {spans.map((r, i) => <div key={i} aria-hidden="true"
          className={"edit-block" + (r.skip ? " removed" : "") + (index === i ? " selected" : "")}
          style={{ left: ratio(r.start)*100+"%", width: (r.end-r.start)/duration*100+"%" }}>
          <b>{i+1} · {r.skip ? "Cut" : r.frame === "inherit" ? "Default" : r.frame}</b>
          <small>{r.mute ? "Muted" : r.gain+" dB"} · {r.captions}</small>
        </div>)}
        <i className="edit-cursor" style={{ left: ratio(at)*100+"%" }} />
        {spans.map((r, i) => i > 0 && <button type="button" key={i} className="edit-handle"
          aria-label={"Move cut " + i} style={{ left: ratio(moving?.index === i ? moving.at : r.start)*100+"%" }}
          onPointerDown={(e) => { e.stopPropagation(); e.currentTarget.setPointerCapture(e.pointerId); setMoving({index:i, at:r.start}); }}
          onPointerMove={(e) => { if (moving?.index === i) setMoving({index:i, at:bounded(i, pointer(e.clientX))}); }}
          onPointerUp={(e) => { if (moving) { move(i, pointer(e.clientX)); setMoving(null); } }}
          onPointerCancel={() => setMoving(null)}
          onKeyDown={(e) => {
            if (["ArrowLeft","ArrowRight"].includes(e.key)) {
              e.preventDefault(); move(i, r.start + (e.key === "ArrowLeft" ? -0.01 : 0.01));
            }
          }} />)}
      </div>
    </div>
    {!wave?.length && <small>{wave ? "Waveform unavailable. Editing is still enabled." : "Reading audio…"}</small>}
    <div className="edit-tools">
      <button type="button" onClick={() => seek(at-0.01)}>−10 ms</button>
      <input type="number" aria-label="Source time in seconds" min={start} max={end} step="0.001"
        key={at} defaultValue={(moving?.at ?? at).toFixed(3)}
        onBlur={(e) => { if (e.target.value) seek(Number(e.target.value)); }}
        onKeyDown={(e) => { if (e.key === "Enter") e.currentTarget.blur(); }} />
      <button type="button" onClick={() => seek(at+0.01)}>+10 ms</button>
      <button type="button" disabled={split.length === spans.length} onClick={() => change(split)}>Split here</button>
    </div>
    <div className="edit-tools">
      <button type="button" disabled={!index} onClick={() => seek(spans[index-1].start)}>Previous</button>
      <output>Section {index+1} / {spans.length}</output>
      <button type="button" disabled={index+1 >= spans.length} onClick={() => seek(active.end)}>Next</button>
    </div>
    <strong>{active.start.toFixed(3)} – {active.end.toFixed(3)}s</strong>
    <div className="edit-tools">
      <button type="button" disabled={!active.skip && kept-(active.end-active.start)<2.99999}
        onClick={() => update({skip:!active.skip})}>{active.skip ? "Restore section" : "Cut section"}</button>
      <button type="button" disabled={!index} onClick={() => {
        const next = spans.slice();
        next.splice(index-1, 2, {...spans[index-1], end:active.end});
        change(next);
      }}>Join using previous settings</button>
    </div>
    <fieldset disabled={active.skip}>
      <label>Camera<select value={active.frame} onChange={(e) => update({frame:e.target.value as TimelineSpan["frame"]})}>
        <option value="inherit">Use clip setting</option><option value="source">Full frame</option>
        <option value="left">Left</option><option value="center">Center</option><option value="right">Right</option>
      </select></label>
      <label>Captions<select value={active.captions} onChange={(e) => update({captions:e.target.value as TimelineSpan["captions"]})}>
        <option value="inherit">Use clip setting</option><option value="upper">Top</option>
        <option value="middle">Middle</option><option value="lower">Bottom</option><option value="off">Hidden</option>
      </select></label>
      <label>Caption delay · {active.offset_ms} ms<input type="range" min="-1000" max="1000" step="10"
        disabled={active.captions === "off"} value={active.offset_ms}
        onChange={(e) => update({offset_ms:Number(e.target.value)})} /></label>
      <label>Gain · {active.gain} dB<input type="range" min="-30" max="12" step="1" disabled={active.mute}
        value={active.gain} onChange={(e) => update({gain:Number(e.target.value)})} /></label>
      <label>Mute section<input type="checkbox" checked={active.mute}
        onChange={(e) => update({mute:e.target.checked})} /></label>
    </fieldset>
    <p>Split at both ends of a passage, then cut or adjust it. Drag a divider to fine-tune it. Manual timing preserves pauses. Positive gain and mastering are applied at render.</p>
    <button type="button" disabled={!rows.length} onClick={() => change([])}>Clear sections and restore automatic pacing</button>
  </div>;
}
