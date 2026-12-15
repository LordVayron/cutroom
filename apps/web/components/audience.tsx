import { useState } from "react";

import { API_URL } from "@/lib/api";

type Result = { title: string; platform: string; views: number; completions: number };

export function Audience() {
  const [rows, setRows] = useState<Result[]>([]);
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);
  async function refresh(file?: File) {
    setBusy(true);
    setMessage("");
    try {
      if (file) {
        const form = new FormData();
        form.set("file", file);
        const response = await fetch(API_URL + "/api/audience/import", { method: "POST", body: form });
        const body = await response.json();
        if (!response.ok) throw new Error(body.detail);
        setMessage(`${body.updated} results imported.`);
      }
      const report = await fetch(API_URL + "/api/audience", { cache: "no-store" });
      if (!report.ok) throw new Error("Could not read results.");
      const data: Result[] = await report.json();
      setRows(data.sort((a, b) => b.completions / Math.max(1, b.views) - a.completions / Math.max(1, a.views)));
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "Import failed.");
    } finally {
      setBusy(false);
    }
  }
  return (
    <details className="layout-report audience-results" onToggle={(event) => {
      if (event.currentTarget.open) void refresh();
    }}>
      <summary>Audience results · {rows.length || "Import CSV"}</summary>
      <p>Download the list of approved cuts, add views and completed plays from your platform, then import the CSV. Blank rows are skipped. New counts replace previous totals for the same edit.</p>
      <a href={API_URL + "/api/audience/template"}>Download CSV template</a>
      <input type="file" aria-label="Import audience CSV" accept=".csv" disabled={busy}
        onChange={(event) => {
          const file = event.target.files?.[0];
          if (file) void refresh(file);
          event.target.value = "";
        }} />
      <p role="status">{busy ? "Loading…" : message}</p>
      {rows.length > 0 && <ul>{rows.map((row, i) => <li key={i}>
        <strong>{row.title}</strong><span>{row.platform} · {row.views.toLocaleString()} views</span>
        <b>{row.views ? (100 * row.completions / row.views).toFixed(1) + "% completed" : "No views yet"}</b>
      </li>)}</ul>}
      <small>Ranking uses completion trends after three clips in a brand and platform reach 100 views each.</small>
    </details>
  );
}

type Cut = { clip_id: string; revision: number; title: string; platform: string };
type Linked = Cut & {
  post_id: string; metrics: Record<string, number>; checked_at: string;
  updated_at: string | null; error: string | null; active: boolean;
};
type Report = { configured: boolean; choices: (Cut & { project: string })[]; posts: Linked[] };

export function Social() {
  const [report, setReport] = useState<Report>();
  const [cut, setCut] = useState("");
  const [post, setPost] = useState("");
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);
  const selected = report?.choices.find(c => c.clip_id + "/" + c.revision === cut);
  async function load(item?: Cut, id?: string, remove = false) {
    if (busy) return;
    if (remove && !window.confirm("Remove this link and its saved counts? The published post stays live.")) return;
    setBusy(true);
    setMessage("");
    const url = API_URL + "/api/audience/social";
    try {
      if (item && id) {
        const result = await fetch(url, {
          method: remove ? "DELETE" : "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ clip_id: item.clip_id, revision: item.revision, post_id: id, refresh_only: item !== selected && !remove }),
        });
        if (!result.ok) {
          const error = await result.json();
          throw new Error(typeof error.detail === "string" ? error.detail : "Check the Buffer post ID.");
        }
        if (item === selected) { setCut(""); setPost(""); }
        setMessage(remove ? "Link removed." : "Metrics checked.");
      }
      const response = await fetch(url, { cache: "no-store" });
      if (!response.ok) throw new Error("Could not load Buffer links.");
      setReport(await response.json());
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "Buffer unavailable.");
    } finally { setBusy(false); }
  }
  return <details className="layout-report audience-results social-results" onToggle={e => {
    if (e.currentTarget.open) void load();
  }}>
    <summary>Buffer performance</summary>
    {report && (!report.configured ?
      <p>Optional · Set BUFFER_API_KEY in the local .env and recreate the API service to enable daily reads. Never enter a key here.</p>
      : report.choices.length ? <>
        <p>Match an approved cut to its published post. Only the Buffer post ID is sent for daily checks.</p>
        <select aria-label="Approved cut" value={cut} onChange={e => setCut(e.target.value)} disabled={busy}>
          <option value="">Select an approved cut</option>
          {report.choices.map(c => <option key={c.clip_id} value={c.clip_id + "/" + c.revision}>
            {c.project} · {c.title} · {c.platform} · r{c.revision}
          </option>)}
        </select>
        <input aria-label="Buffer post ID" placeholder="24-character Buffer post ID" autoComplete="off"
          value={post} disabled={busy} onChange={e => setPost(e.target.value.trim())} />
        <button type="button" disabled={busy || !selected || !/^[a-f0-9]{24}$/i.test(post)}
          onClick={() => void load(selected, post)}>Link and refresh</button>
      </> : <p>No unlinked approved cuts available.</p>)}
    <p role="status">{busy ? "Checking…" : message}</p>
    {report?.posts.map(row => <article key={row.post_id}>
      <strong>{row.title} · {row.platform} · r{row.revision}</strong>
      <p>{Object.entries(row.metrics).map(([name, n]) => n.toLocaleString() + " " + name).join(" · ")}</p>
      <small>{row.active ? "Checked" : "Paused · last checked"} {new Date(row.checked_at).toLocaleString()}
        {row.updated_at && " · Counts as of " + new Date(row.updated_at).toLocaleString()}</small>
      {row.error && <p role="alert">{row.error}</p>}
      <div>
        {report.configured && row.active && <button type="button" disabled={busy}
          onClick={() => void load(row, row.post_id)}>Refresh</button>}
        <button type="button" disabled={busy} onClick={() => void load(row, row.post_id, true)}>Disconnect</button>
      </div>
    </article>)}
    {report?.configured && <small>Ranking compares reactions and comments after three cuts in a brand and platform reach 100 views or 100 impressions each. Views and impressions are compared separately.</small>}
  </details>;
}
