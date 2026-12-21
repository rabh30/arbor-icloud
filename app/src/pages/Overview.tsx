import { useState } from "react";
import { api } from "../backend";
import type { PageProps } from "../App";
import { bytes, num, pct, PART_NAMES, when } from "../format";
import { SignInForm } from "./SignInForm";
import { ProgressBar } from "./Backup";

// Apple's collections, in the order iCloud shows them.
const COLLECTIONS = ["Favorites", "Videos", "Live", "Screenshots", "Panoramas", "Slo-mo", "Time-lapse", "Bursts", "Hidden", "Recently Deleted"];

export function Overview({ status, inv, session, jobs, active, startJob, stopJob, setPage, onCheckSession }: PageProps & { onCheckSession: () => void }) {
  const [stopping, setStopping] = useState(false);
  if (!status) return <div className="empty">Loading…</div>;

  const scan = jobs.scan;
  const data = inv && inv.last_scan ? inv : null;
  const lastScan = data?.last_scan;
  const unfinished = lastScan && lastScan.status !== "done" && !scan.running;
  const sp = scan.progress;
  const icloudLibrary = data?.icloud_counts["Library"];
  const dl = jobs.download;

  return (
    <div className="stack">
      {!status.apple_id ? (
        <section className="card">
          <h2>Sign in to iCloud Photos</h2>
          <SignInForm initialId="" adp={false} onSignIn={api.openSignIn} cta="Sign in" />
        </section>
      ) : (
        <section className="card row-card">
          <div>
            <div className="label">Apple Account</div>
            <div className="big-id">{status.apple_id}</div>
          </div>
          <SessionPill state={session.state} />
          <div className="actions">
            {session.state === "need-login" && (
              <button className="btn" onClick={() => api.openSignIn(status.apple_id!, status.adp_web_access)}>Sign in</button>
            )}
            {(session.state === "ok" || session.state === "unknown") && (
              <button className="btn ghost" onClick={onCheckSession}>Check again</button>
            )}
          </div>
          {session.state === "need-login" && (
            <p className="hint full">
              A window opens where you type your password and the code Apple sends to your iPhone. Arbor never sees
              the code. Come back here when it says you're signed in.
            </p>
          )}
        </section>
      )}

      {data && (
        <section className="card">
          <div className="card-head">
            <div>
              <h2>Backup</h2>
              <p className="hint">
                {num(data.archived_files)} of {num(data.total_files)} files on your archive drives ·{" "}
                {bytes(data.archived_bytes)} of {bytes(data.total_bytes)}
                {data.failed_files ? ` · ${num(data.failed_files)} to retry` : ""}
              </p>
            </div>
            <button className={dl.running ? "btn ghost" : "btn"} onClick={() => setPage("backup")}>
              {dl.running ? "View progress" : data.archived_files ? "Continue backup" : "Set up backup"}
            </button>
          </div>
          <ProgressBar value={pct(data.archived_bytes, data.total_bytes)} />
          {dl.running && dl.progress?.files_total != null && (
            <p className="hint">Backing up: {num(dl.progress.files_done ?? 0)} of {num(dl.progress.files_total)} files in this run</p>
          )}
        </section>
      )}

      {status.apple_id && (
        <section className="card">
          <div className="card-head">
            <div>
              <h2>Library scan</h2>
              <p className="hint">Lists everything in iCloud Photos so you can see what a backup needs. Downloads nothing.</p>
            </div>
            {scan.running ? (
              <button className="btn ghost" disabled={stopping} onClick={() => { setStopping(true); stopJob().finally(() => setStopping(false)); }}>
                {stopping ? "Stopping…" : "Stop"}
              </button>
            ) : (
              <button className="btn" onClick={() => startJob("scan")} disabled={session.state === "checking" || !!active}>
                {data ? "Scan again" : "Scan library"}
              </button>
            )}
          </div>
          {scan.running && (
            <div className="progress">
              <ProgressBar value={sp?.total ? pct(sp.done ?? 0, sp.total) : null} />
              <div className="progress-text">
                <span>{sp?.message ?? "Starting…"}</span>
                {sp?.total ? <span className="num">{num(sp.done ?? 0)} of {num(sp.total)}</span> : null}
              </div>
            </div>
          )}
          {!scan.running && scan.finished && (
            <p className="hint">
              {scan.finished.status === "done"
                ? `Scan finished: ${num(scan.finished.items ?? 0)} items, ${scan.finished.albums ?? 0} albums.`
                : scan.finished.message}
            </p>
          )}
          {scan.error && <div className="note bad">{scan.error}</div>}
          {active && active !== "scan" && !scan.running && <p className="hint muted">Scanning is available when the current job ends.</p>}
          {lastScan && !scan.running && (
            <p className="hint muted">
              Last scan {when(lastScan.started_utc)}
              {unfinished ? ` · unfinished (${lastScan.items_seen.toLocaleString()} items listed). Scan again to finish.` : ""}
            </p>
          )}
        </section>
      )}

      {data && (
        <>
          <div className="stats">
            <Stat label="Photos" value={num(data.photos)} sub={bytes(data.photo_bytes)} />
            <Stat label="Videos" value={num(data.videos)} sub={bytes(data.video_bytes)} />
            <Stat label="Full backup size" value={bytes(data.total_bytes)} sub="originals and all parts" />
            <Stat label="Albums" value={num(data.albums.length)} sub="your own albums" />
          </div>
          {icloudLibrary != null && icloudLibrary !== data.photos + data.videos && data.has_complete_scan && (
            <div className="note">
              iCloud reports {num(icloudLibrary)} items in the library; the scan listed {num(data.photos + data.videos)}.
              Items added or deleted during the scan can cause a small difference.
            </div>
          )}

          <div className="grid2">
            <section className="card">
              <h2>What a full backup downloads</h2>
              <Bars rows={data.parts.map((p) => ({ label: PART_NAMES[p.kind] ?? p.kind, value: p.bytes, note: `${num(p.files)} files` }))} />
            </section>
            <section className="card">
              <h2>By year taken</h2>
              <Bars rows={data.years.map((y) => ({ label: y.year === "unknown" ? "No date" : y.year, value: y.bytes, note: `${num(y.photos + y.videos)} items` }))} />
            </section>
          </div>

          <section className="card">
            <h2>iCloud's own collections</h2>
            <p className="hint">Counts as iCloud reports them. Hidden and Recently Deleted are not part of the library above and aren't backed up.</p>
            <div className="kv">
              {COLLECTIONS.filter((c) => c in data.icloud_counts).map((c) => (
                <div key={c} className="kv-row">
                  <span>{c}</span>
                  <span className="num">{data.icloud_counts[c] == null ? "not available" : num(data.icloud_counts[c]!)}</span>
                </div>
              ))}
            </div>
          </section>
        </>
      )}

      {status.apple_id && !data && !scan.running && (
        <div className="empty">No scan yet. Once you're signed in, scan the library to see what's in it.</div>
      )}
    </div>
  );
}

function SessionPill({ state }: { state: PageProps["session"]["state"] }) {
  const text = { unknown: "Not checked", checking: "Checking with Apple…", ok: "Signed in", "need-login": "Sign-in needed" }[state];
  const cls = { unknown: "", checking: "", ok: "ok", "need-login": "warn" }[state];
  return <span className={`pill ${cls}`}>{text}</span>;
}

function Stat({ label, value, sub }: { label: string; value: string; sub: string }) {
  return (
    <div className="stat">
      <div className="label">{label}</div>
      <div className="stat-v">{value}</div>
      <div className="stat-s">{sub}</div>
    </div>
  );
}

function Bars({ rows }: { rows: { label: string; value: number; note: string }[] }) {
  const max = Math.max(1, ...rows.map((r) => r.value));
  if (!rows.length) return <p className="hint muted">Nothing yet.</p>;
  return (
    <div className="bars">
      {rows.map((r) => (
        <div key={r.label} className="bar-row">
          <span className="bar-label">{r.label}</span>
          <span className="bar-track"><i style={{ width: `${(r.value / max) * 100}%` }} /></span>
          <span className="num bar-val">{bytes(r.value)}</span>
          <span className="bar-note">{r.note}</span>
        </div>
      ))}
    </div>
  );
}
