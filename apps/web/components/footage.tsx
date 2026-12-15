import { useRef, useState } from "react";

import { api, API_URL, type Footage } from "@/lib/api";

export function FootageLibrary({ onRender, onBusy, onStock }: {
  onRender?: (ids: string[]) => Promise<void>;
  onBusy?: (busy: boolean) => void;
  onStock?: () => Promise<void>;
}) {
  const file = useRef<HTMLInputElement>(null);
  const [items, setItems] = useState<Footage[]>([]);
  const [ids, setIds] = useState<string[]>([]);
  const [tags, setTags] = useState("");
  const [license, setLicense] = useState("");
  const [confirmed, setConfirmed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [loaded, setLoaded] = useState(false);

  async function run(action: () => Promise<void>) {
    setError("");
    setBusy(true);
    onBusy?.(true);
    try { await action(); }
    catch (e) { setError(e instanceof Error ? e.message : "Footage unavailable"); }
    finally { setBusy(false); onBusy?.(false); }
  }

  async function upload() {
    const video = file.current?.files?.[0];
    if (!video) throw new Error("Choose a video first.");
    const body = new FormData();
    body.set("file", video);
    body.set("tags", tags);
    body.set("license_note", license);
    body.set("confirmed", String(confirmed));
    const asset = await api.addFootage(body);
    setItems((old) => [asset, ...old.filter((item) => item.id !== asset.id)]);
    setIds((old) => [...new Set([...old, asset.id])]);
    setTags("");
    setLicense("");
    setConfirmed(false);
    if (file.current) file.current.value = "";
  }

  return (
    <details className="layout-report footage-library" onToggle={(event) => {
      if (event.currentTarget.open && !loaded && !busy) void run(async () => {
        setItems(await api.footage());
        setLoaded(true);
      });
    }}>
      <summary>Automatic B-roll · {ids.length ? ids.length + " selected" : "Optional"}</summary>
      <p>Wikimedia Commons searches use preset topics only. Clips without matching CC0 footage stay on camera. Review the source and any third-party rights before publishing.</p>
      {onStock ? <button className="edition-action" type="button" disabled={busy}
        onClick={() => void run(onStock)}>Create a separate cut with CC0 footage</button>
        : <label><input type="checkbox" name="auto_stock" value="true" />
          Find CC0 footage automatically for this batch</label>}
      <p>Choose footage from this computer. Matching words trigger up to three short cutaways per clip.
        The podcast audio continues throughout. Unmatched passages stay on camera.</p>
      {items.length > 0 && <ul>{items.map((item) => (
        <li key={item.id}>
          <video controls muted playsInline preload="none" src={API_URL + "/api/broll/" + item.id}
            aria-label={"Preview " + item.tags} />
          {item.source_url && <a href={item.source_url} target="_blank" rel="noreferrer">{item.title} · CC0</a>}
          <label>
            <input type="checkbox" name="cutaway_ids" value={item.id} checked={ids.includes(item.id)}
              disabled={busy || (ids.length >= 40 && !ids.includes(item.id))}
              onChange={(e) => setIds(e.target.checked ? [...ids, item.id] : ids.filter((id) => id !== item.id))} />
            <span>{item.tags}<small>{item.license_note}</small></span>
          </label>
        </li>
      ))}</ul>}
      <fieldset disabled={busy} onKeyDown={(event) => {
        if (event.key === "Enter" && event.target instanceof HTMLInputElement
          && event.target.type === "text") event.preventDefault();
      }}>
        <legend>Add local footage</legend>
        <small>MP4 or MOV · 250 MB max · the first 8 seconds are saved without sound.</small>
        <input ref={file} type="file" accept="video/mp4,video/quicktime" aria-label="B-roll video" />
        <input aria-label="Footage tags" placeholder="Words to match, e.g. ocean, waves" maxLength={180}
          value={tags} onChange={(e) => setTags(e.target.value)} />
        <input aria-label="License note" placeholder="Source or license reference" maxLength={240}
          value={license} onChange={(e) => setLicense(e.target.value)} />
        <label><input type="checkbox" checked={confirmed} onChange={(e) => setConfirmed(e.target.checked)} />
          I own this video or have permission to use it.</label>
        <button type="button" className="edition-action" disabled={!tags.trim() || !license.trim() || !confirmed || ids.length >= 40}
          onClick={() => void run(upload)}>Add and select</button>
      </fieldset>
      {busy && <p role="status">Preparing footage…</p>}
      {error && <p role="alert">{error}</p>}
      {onRender && <button type="button" className="edition-action" disabled={busy || !ids.length}
        onClick={() => void run(() => onRender(ids))}>Render a separate B-roll cut</button>}
    </details>
  );
}
