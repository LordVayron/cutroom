import type { TimelineSpan } from "./api";

export const ms = (time: number) => Math.round(time * 1000) / 1000;

export function section(start: number, end: number): TimelineSpan {
  return { start, end, frame: "inherit", captions: "inherit", skip: false, mute: false, gain: 0, offset_ms: 0 };
}

export function fitTimeline(rows: TimelineSpan[], start: number, end: number) {
  if (!rows.length) return [];
  const kept = rows.filter((r) => Math.min(r.end, end) - Math.max(r.start, start) >= 0.14999);
  return kept.length ? kept.map((r, i) => ({
    ...r, start: i ? r.start : start, end: i === kept.length - 1 ? end : r.end,
  })) : [section(start, end)];
}

export function splitAt(rows: TimelineSpan[], time: number) {
  const at = ms(time);
  if (rows.length >= 40) return rows;
  return rows.flatMap((row) => at - row.start >= 0.14999 && row.end - at >= 0.14999
    ? [{ ...row, end: at }, { ...row, start: at }] : [row]);
}

export function nextVisible(rows: TimelineSpan[], at: number) {
  const current = rows.find((r) => !r.skip && r.end > at);
  return current ? Math.max(at, current.start) : null;
}
