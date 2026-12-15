import { useState } from "react";
import { API_URL, type Clip, type Project } from "@/lib/api";
import { DownloadIcon } from "./icons";

function ready(c: Clip) {
  return c.render_url && ["rendered", "approved"].includes(c.status)
    && (["passed", "warning"].includes(c.quality.status)
      || (c.status === "approved" && c.quality.status === "not_checked"));
}

export function Delivery({ project, clip }: { project: Project; clip: Clip }) {
  const choices = project.clips.filter(ready).sort((a, b) => a.start_seconds - b.start_seconds);
  const [ids, setIds] = useState(ready(clip) ? [clip.id] : []);
  const [message, setMessage] = useState("");
  const [caption, setCaption] = useState("");
  const [merged, setMerged] = useState("");
  const [busy, setBusy] = useState("");
  const picked = choices.filter(c => ids.includes(c.id));
  const url = (mode: string, keys: string[]) =>
    API_URL + "/api/projects/" + project.id + "/delivery/" + mode + "?ids=" + keys.join(",");

  async function copy(value: string, label: string) {
    try {
      await navigator.clipboard.writeText(value);
      setMessage(label + " copied");
    } catch { setMessage("Clipboard unavailable. Select the text to copy manually."); }
  }

  async function prepareCaption() {
    if (caption) return;
    try {
      const response = await fetch(url("caption", [clip.id]));
      if (!response.ok) throw new Error();
      setCaption(await response.json());
    } catch { setMessage("Caption unavailable. Try again after checking the render."); }
  }

  async function bundle(mode: "merge" | "zip") {
    setBusy(mode);
    setMessage("");
    try {
      const response = await fetch(url(mode, picked.map(c => c.id)));
      if (!response.ok) throw new Error((await response.json()).detail);
      const link = document.createElement("a");
      link.href = URL.createObjectURL(await response.blob());
      link.download = mode === "zip" ? "Clips.zip" :
        (picked[0].title.replace(/\s*[–—-]?\s*part(?:e)?\s+\d+$/i, "").replace(/[<>:"/\\|?*]/g, " ").trim() || "Clip") + ".mp4";
      link.click();
      setTimeout(() => URL.revokeObjectURL(link.href), 60000);
      setMessage("Download started");
      if (mode === "merge") {
        const draft = await fetch(url("caption", picked.map(c => c.id)));
        if (draft.ok) setMerged(await draft.json());
      }
    } catch (e) { setMessage(e instanceof Error ? e.message : "Download failed"); }
    finally { setBusy(""); }
  }

  return <section className="delivery" aria-label="Clip downloads">
    <div><strong>{clip.title}</strong>
      <button type="button" onClick={() => copy(clip.title, "Title")}>Copy title</button></div>
    {ready(clip) && <>
      <a className="primary-action" href={API_URL + "/api/clips/" + clip.id + "/export"}
        onClick={() => void prepareCaption()}>Download MP4 <DownloadIcon /></a>
      {caption ? <>
        <textarea aria-label="Social caption" rows={4} value={caption} onChange={e => setCaption(e.target.value)} />
        <button type="button" onClick={() => copy(caption, "Caption")}>Copy caption</button>
      </> : <button type="button" onClick={prepareCaption}>Draft social caption · free</button>}
    </>}
    {choices.length > 1 && <details>
      <summary>Batch download or merge</summary>
      <div>
        <button type="button" disabled={!!busy} onClick={() => setIds(choices.slice(0, 50).map(c => c.id))}>
          {choices.length > 50 ? "Select first 50" : "Select all"}</button>
        <button type="button" disabled={!!busy} onClick={() => setIds([])}>Clear</button>
      </div>
      <fieldset disabled={!!busy}>
        {choices.map(c => <label key={c.id}>
          <input type="checkbox" checked={ids.includes(c.id)}
            disabled={picked.length >= 50 && !ids.includes(c.id)}
            onChange={e => setIds(e.target.checked ? [...ids, c.id] : ids.filter(id => id !== c.id))} />
          {c.title}{c.quality.status === "warning" && " · QC warning"}
        </label>)}
      </fieldset>
      <p>ZIP includes caption drafts. Choose two to join in episode order. Both originals stay intact.</p>
      <div>
        <button type="button" disabled={!picked.length || !!busy} onClick={() => bundle("zip")}>
          {busy === "zip" ? "Packing…" : "ZIP (" + picked.length + ")"}</button>
        <button type="button" disabled={picked.length !== 2 || !!busy} onClick={() => bundle("merge")}>
          {busy === "merge" ? "Joining…" : "Merge MP4"}</button>
      </div>
      {merged && <>
        <textarea aria-label="Last merge caption" rows={4} value={merged} onChange={e => setMerged(e.target.value)} />
        <button type="button" onClick={() => copy(merged, "Merged caption")}>Copy last merge caption</button>
      </>}
    </details>}
    <span role="status">{message}</span>
  </section>;
}
