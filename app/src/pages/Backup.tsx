import { useEffect, useMemo, useState } from "react";
import { open } from "@tauri-apps/plugin-dialog";
import { api, errorText, type Plan, type Selection, type Volume } from "../backend";
import type { PageProps } from "../App";
import { bytes, duration, num, pct, speed, when } from "../format";
import { Icon } from "../icons";

const DEFAULT_SELECTION: Selection = { media: "all", year_from: null, year_to: null, album_ids: null, parts: ["original", "live", "edited", "alternative"] };
const SAVED = "arbor.selection";

function loadSelection(): Selection {
  try {
    return { ...DEFAULT_SELECTION, ...JSON.parse(localStorage.getItem(SAVED) ?? "{}") };
  } catch {
    return DEFAULT_SELECTION;
  }
}

export function ProgressBar({ value }: { value: number | null }) {
  return (
    <div className="bar" role="progressbar" aria-valuenow={value ?? undefined} aria-valuemin={0} aria-valuemax={100}>
      <i className={value === null ? "indet" : ""} style={value === null ? undefined : { width: `${value}%` }} />
    </div>
  );
}

export function Backup({ inv, volumes, session, jobs, active, startJob, stopJob, refresh }: PageProps) {
  const [sel, setSel] = useState<Selection>(loadSelection);
  const [plan, setPlan] = useState<Plan | null>(null);
  const [planError, setPlanError] = useState<string | null>(null);
  const data = inv && inv.last_scan ? inv : null;
  const dl = jobs.download;

  useEffect(() => {
    localStorage.setItem(SAVED, JSON.stringify(sel));
    if (!data) return;
    const t = window.setTimeout(() => {
      api.plan(sel).then((p) => {
        if (p.ok) { setPlan(p); setPlanError(null); } else setPlanError(p.message);
      }).catch((e) => setPlanError(errorText(e)));
    }, 250);
    return () => window.clearTimeout(t);
  }, [sel, data, volumes, dl.running]);

  if (!data)
    return (
      <div className="stack">
        <Drives volumes={volumes} refresh={refresh} disabled={dl.running} />
        <div className="empty">
          Then scan the library (on Overview), so Arbor knows what there is to back up and you can choose what goes to these drives.
        </div>
      </div>
    );

  const online = volumes.filter((v) => v.online);
  const fits = plan ? plan.todo_bytes <= plan.room_bytes : true;
  const canStart = !active && online.length > 0 && !!plan && plan.todo_files > 0;

  return (
    <div className="stack">
      <Drives volumes={volumes} refresh={refresh} disabled={dl.running} />

      {dl.running || dl.finished || dl.error ? <DownloadProgress job={dl} onStop={stopJob} /> : null}

      <section className="card">
        <h2>What to back up</h2>
        <Choices sel={sel} setSel={setSel} years={data.years.map((y) => y.year).filter((y) => y !== "unknown").map(Number)} albums={data.albums} disabled={dl.running} />
      </section>

      <section className="card">
        <div className="card-head">
          <div>
            <h2>Summary</h2>
            {plan ? (
              <div className="summary">
                <div><span className="label">To download</span><b className="num">{bytes(plan.todo_bytes)}</b><span className="hint">{num(plan.todo_files)} files</span></div>
                <div><span className="label">Already backed up</span><b className="num">{bytes(plan.done_bytes)}</b><span className="hint">{num(plan.done_files)} files</span></div>
                <div><span className="label">Selected</span><b className="num">{num(plan.items)}</b><span className="hint">{num(plan.photos)} photos · {num(plan.videos)} videos</span></div>
                <div><span className="label">Room on drives</span><b className="num">{bytes(plan.room_bytes)}</b><span className="hint">{plan.drives_online} of {plan.drives_total} connected</span></div>
              </div>
            ) : (
              <p className="hint">{planError ?? "Working it out…"}</p>
            )}
          </div>
          {dl.running ? null : (
            <button className="btn" disabled={!canStart} onClick={() => startJob("download", sel)}>
              <Icon name="dl" /> {plan && plan.done_files > 0 ? "Continue backup" : "Start backup"}
            </button>
          )}
        </div>
        {plan && !online.length && <div className="note">Add an archive drive above first.</div>}
        {plan && online.length > 0 && !fits && plan.todo_files > 0 && (
          <div className="note">
            This needs {bytes(plan.todo_bytes - plan.room_bytes)} more than your drives have room for. You can start anyway: the
            backup pauses when the drives are full, and continues when you add another drive.
          </div>
        )}
        {plan && plan.todo_files === 0 && plan.files > 0 && <p className="hint ok-text">Everything you selected is backed up.</p>}
        {session.state === "need-login" && <p className="hint">You'll need to sign in (Overview) before the backup can start.</p>}
        {active && !dl.running && <p className="hint muted">Available when the current {active === "scan" ? "scan" : "check"} ends.</p>}
      </section>

      <Verify job={jobs.verify} disabled={!!active && !jobs.verify.running} onStart={() => startJob("verify")} onStop={stopJob} hasFiles={data.archived_files > 0} />
    </div>
  );
}

function Drives({ volumes, refresh, disabled }: { volumes: Volume[]; refresh: () => Promise<unknown>; disabled: boolean }) {
  const [error, setError] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);

  const add = async () => {
    setError(null);
    setNote(null);
    const picked = await open({ directory: true, title: "Choose a folder for the archive (a new, empty folder is best)" });
    if (typeof picked !== "string") return;
    try {
      const r = await api.addVolume(picked, 10);
      if (!r.ok) setError(r.message ?? "Couldn't use that folder");
      else if (r.reconnected) setNote("That folder already had an Arbor archive. It's connected again.");
      await refresh();
    } catch (e) {
      setError(errorText(e));
    }
  };

  return (
    <section className="card">
      <div className="card-head">
        <div>
          <h2>Archive drives</h2>
          <p className="hint">
            Where the photos go. Arbor fills them in order and stops before a drive goes below the space you keep free. When
            one is full, add another and continue. An external drive is still recognised if its letter changes.
          </p>
        </div>
        <button className="btn ghost" onClick={add} disabled={disabled}><Icon name="drive" /> Add drive or folder</button>
      </div>
      {volumes.length === 0 ? (
        <p className="hint muted">No archive drive yet.</p>
      ) : (
        <div className="drives">
          {volumes.map((v) => <DriveRow key={v.id} v={v} refresh={refresh} setError={setError} />)}
        </div>
      )}
      {note && <p className="hint ok-text">{note}</p>}
      {error && <div className="note bad">{error}</div>}
    </section>
  );
}

function DriveRow({ v, refresh, setError }: { v: Volume; refresh: () => Promise<unknown>; setError: (e: string | null) => void }) {
  const [keep, setKeep] = useState(String(Math.round(v.keep_free_bytes / 1024 ** 3)));
  const changed = Number(keep) !== Math.round(v.keep_free_bytes / 1024 ** 3);
  const save = async () => {
    const r = await api.setKeepFree(v.id, Number(keep));
    if (!r.ok) setError(r.message ?? "Couldn't save");
    await refresh();
  };
  return (
    <div className={v.online ? "drive" : "drive off"}>
      <Icon name="drive" />
      <div className="drive-main">
        <div className="drive-path">{v.path}</div>
        <div className="hint">
          {v.online ? `${bytes(v.free_bytes)} free · room for Arbor ${bytes(v.room_bytes)}` : `Not connected · last seen ${when(v.last_seen_utc)}`}
          {" · "}{num(v.files)} files ({bytes(v.bytes)}) stored
        </div>
      </div>
      <label className="keep">
        <span className="label">Keep free</span>
        <input type="number" min={0} step={1} value={keep} onChange={(e) => setKeep(e.target.value)} />
        <span className="hint">GB</span>
      </label>
      {changed && <button className="btn sm" onClick={save} disabled={keep === "" || Number(keep) < 0}>Save</button>}
      <button className="btn ghost sm" disabled={!v.online} onClick={() => api.openVolume(v.id).catch((e) => setError(errorText(e)))}>
        <Icon name="ext" /> Open
      </button>
    </div>
  );
}

function Choices({ sel, setSel, years, albums, disabled }: {
  sel: Selection; setSel: (s: Selection) => void; years: number[]; albums: { id: string; path: string; items: number }[]; disabled: boolean;
}) {
  const set = (patch: Partial<Selection>) => setSel({ ...sel, ...patch });
  const togglePart = (p: string) => set({ parts: sel.parts.includes(p) ? sel.parts.filter((x) => x !== p) : [...sel.parts, p] });
  const picked = useMemo(() => new Set(sel.album_ids ?? []), [sel.album_ids]);
  const toggleAlbum = (id: string) => {
    const n = new Set(picked);
    n.has(id) ? n.delete(id) : n.add(id);
    set({ album_ids: [...n] });
  };

  return (
    <fieldset className="choices" disabled={disabled}>
      <div className="choice-row">
        <span className="label">Media</span>
        <div className="seg">
          {(["all", "photo", "video"] as const).map((m) => (
            <button key={m} type="button" className={sel.media === m ? "on" : ""} onClick={() => set({ media: m })}>
              {{ all: "Photos and videos", photo: "Photos only", video: "Videos only" }[m]}
            </button>
          ))}
        </div>
      </div>

      <div className="choice-row">
        <span className="label">Years</span>
        <select value={sel.year_from ?? ""} onChange={(e) => set({ year_from: e.target.value ? Number(e.target.value) : null })}>
          <option value="">From the first</option>
          {years.map((y) => <option key={y} value={y}>{y}</option>)}
        </select>
        <span className="hint">to</span>
        <select value={sel.year_to ?? ""} onChange={(e) => set({ year_to: e.target.value ? Number(e.target.value) : null })}>
          <option value="">the latest</option>
          {years.map((y) => <option key={y} value={y}>{y}</option>)}
        </select>
      </div>

      <div className="choice-row">
        <span className="label">Albums</span>
        <div className="seg">
          <button type="button" className={sel.album_ids === null ? "on" : ""} onClick={() => set({ album_ids: null })}>Whole library</button>
          <button type="button" className={sel.album_ids !== null ? "on" : ""} onClick={() => set({ album_ids: sel.album_ids ?? [] })}>Only some albums</button>
        </div>
      </div>
      {sel.album_ids !== null && (
        <div className="album-pick">
          <div className="actions">
            <button type="button" className="btn ghost sm" onClick={() => set({ album_ids: albums.map((a) => a.id) })}>Select all</button>
            <button type="button" className="btn ghost sm" onClick={() => set({ album_ids: [] })}>Clear</button>
            <span className="hint">{picked.size} selected</span>
          </div>
          <div className="album-list">
            {albums.map((a) => (
              <label key={a.id} className="check">
                <input type="checkbox" checked={picked.has(a.id)} onChange={() => toggleAlbum(a.id)} />
                <span>{a.path.replace(/\//g, " › ")}</span>
                <span className="hint num">{num(a.items)}</span>
              </label>
            ))}
          </div>
        </div>
      )}

      <div className="choice-row">
        <span className="label">Include</span>
        <label className="check"><input type="checkbox" checked disabled /> <span>Originals</span></label>
        <label className="check"><input type="checkbox" checked={sel.parts.includes("live")} onChange={() => togglePart("live")} /> <span>Live Photo videos</span></label>
        <label className="check"><input type="checkbox" checked={sel.parts.includes("edited")} onChange={() => togglePart("edited")} /> <span>Edited versions</span></label>
        <label className="check"><input type="checkbox" checked={sel.parts.includes("alternative")} onChange={() => togglePart("alternative")} /> <span>RAW / alternates</span></label>
      </div>
      <p className="hint">Files are saved as Year\Month\name, with the date the photo was taken. Nothing in iCloud is changed or deleted.</p>
    </fieldset>
  );
}

function DownloadProgress({ job, onStop }: { job: PageProps["jobs"]["download"]; onStop: () => Promise<void> }) {
  const [stopping, setStopping] = useState(false);
  const p = job.progress;
  const f = job.finished;
  const left = p && p.speed ? ((p.bytes_total ?? 0) - (p.bytes_done ?? 0)) / p.speed : NaN;

  return (
    <section className="card accent">
      <div className="card-head">
        <h2>{job.running ? "Backing up" : "Last backup run"}</h2>
        {job.running && (
          <button className="btn ghost" disabled={stopping} onClick={() => { setStopping(true); onStop().finally(() => setStopping(false)); }}>
            {stopping ? "Stopping…" : "Stop"}
          </button>
        )}
      </div>
      {job.running && (
        <div className="progress">
          <ProgressBar value={p?.bytes_total ? pct(p.bytes_done ?? 0, p.bytes_total) : null} />
          <div className="progress-text">
            <span>{p?.current ? `${p.current} → ${p.volume}` : "Listing items from iCloud…"}</span>
            <span className="num">
              {p ? `${bytes(p.bytes_done)} of ${bytes(p.bytes_total)} · ${num(p.files_done ?? 0)} of ${num(p.files_total ?? 0)} files` : ""}
            </span>
          </div>
          <div className="progress-text">
            <span>{p?.speed ? `${speed(p.speed)}${duration(left) ? ` · about ${duration(left)} left` : ""}` : ""}</span>
            <span>{p?.files_failed ? `${num(p.files_failed)} to retry later` : ""}</span>
          </div>
          <p className="hint muted">You can stop at any time; the next run continues where this one stopped.</p>
        </div>
      )}
      {!job.running && f && (
        <div className={f.status === "done" ? "note ok" : f.status === "stopped" ? "note" : "note bad"}>
          {f.status === "done" && `Backup finished: ${num(f.files_done ?? 0)} files (${bytes(f.bytes_done)}).`}
          {f.status === "stopped" && f.message}
          {f.status === "drive_full" && "The archive drives are full. Add another drive above, then continue the backup."}
          {f.status === "failed" && f.message}
          {f.files_failed ? ` ${num(f.files_failed)} files couldn't be downloaded; they'll be retried next time.` : ""}
          {f.not_found ? ` ${num(f.not_found)} items are no longer in iCloud; scan again to update the list.` : ""}
        </div>
      )}
      {!job.running && job.error && <div className="note bad">{job.error}</div>}
    </section>
  );
}

function Verify({ job, disabled, onStart, onStop, hasFiles }: {
  job: PageProps["jobs"]["verify"]; disabled: boolean; onStart: () => void; onStop: () => Promise<void>; hasFiles: boolean;
}) {
  const p = job.progress;
  const f = job.finished;
  return (
    <section className="card">
      <div className="card-head">
        <div>
          <h2>Check the archive</h2>
          <p className="hint">Reads every saved file and compares it with the fingerprint (SHA-256) taken when it was downloaded. Changes nothing.</p>
        </div>
        {job.running ? (
          <button className="btn ghost" onClick={onStop}>Stop</button>
        ) : (
          <button className="btn ghost" disabled={disabled || !hasFiles} onClick={onStart}><Icon name="check" /> Check now</button>
        )}
      </div>
      {job.running && (
        <div className="progress">
          <ProgressBar value={p?.bytes_total ? pct(p.bytes_done ?? 0, p.bytes_total) : null} />
          <div className="progress-text">
            <span>{p ? `${num(p.files_done ?? 0)} of ${num(p.files_total ?? 0)} files` : "Starting…"}</span>
            <span>{p ? `${bytes(p.bytes_done)} of ${bytes(p.bytes_total)}` : ""}</span>
          </div>
        </div>
      )}
      {!job.running && f && (
        <>
          <div className={(f.missing || f.changed) ? "note bad" : "note ok"}>
            {num(f.ok ?? 0)} files OK
            {f.missing ? ` · ${num(f.missing)} missing` : ""}
            {f.changed ? ` · ${num(f.changed)} changed or damaged` : ""}
            {f.offline ? ` · ${num(f.offline)} on drives that aren't connected` : ""}
            {f.status === "stopped" ? " · stopped before the end" : ""}
          </div>
          {f.problems && f.problems.length > 0 && (
            <div className="problems">
              {f.problems.map((x) => <div key={x.path} className="mono-row"><span className="pill warn">{x.result}</span> {x.path}</div>)}
              <p className="hint">These are downloaded again on the next backup run. A fresh copy is saved next to any file that's still there; nothing is replaced.</p>
            </div>
          )}
        </>
      )}
      {!job.running && job.error && <div className="note bad">{job.error}</div>}
    </section>
  );
}
