import { useState } from "react";
import { api, errorText, type InventoryData, type Volume } from "../backend";
import type { PageProps } from "../App";
import { bytes, duration, num, pct, speed, when } from "../format";
import { CloudToDrive, Icon } from "../icons";
import { ProgressBar } from "./Backup";

// Apple's collections, in the order iCloud shows them.
const COLLECTIONS = ["Favorites", "Videos", "Live", "Screenshots", "Panoramas", "Slo-mo", "Time-lapse", "Bursts", "Hidden", "Recently Deleted"];

type Props = PageProps & { onCheckSession: () => void; onSignIn: () => void };

export function Overview(props: Props) {
  const { status, inv, session, jobs, onSignIn } = props;
  if (!status) return <div className="empty">Loading…</div>;
  const data = inv && inv.last_scan ? inv : null;
  const signedOut = !status.apple_id || session.state === "need-login";

  return (
    <div className="stack">
      {signedOut && (
        <section className="banner">
          <CloudToDrive small />
          <div>
            <b>{status.apple_id ? "Sign in again to continue" : "Sign in to start"}</b>
            <span>
              {status.apple_id
                ? "Apple's sign-in has expired. Your scan results and archive are kept."
                : "Connect your Apple Account to see your library and back it up."}
            </span>
          </div>
          <button className="btn big" onClick={onSignIn}><Icon name="key" /> Sign in</button>
        </section>
      )}

      {status.apple_id && (
        <div className="grid-main">
          {data ? <BackupCard {...props} data={data} /> : <ScanCard {...props} />}
          <AccountCard {...props} />
        </div>
      )}

      {data && (
        <>
          {jobs.scan.running || data.last_scan.status !== "done" ? <ScanCard {...props} /> : null}
          <div className="stats">
            <Stat label="Photos" value={num(data.photos)} sub={bytes(data.photo_bytes)} />
            <Stat label="Videos" value={num(data.videos)} sub={bytes(data.video_bytes)} />
            <Stat label="Full backup" value={bytes(data.total_bytes)} sub="originals, Live, edits" />
            <Stat label="Albums" value={num(data.albums.length)} sub="your own albums" />
          </div>
          <Mismatch data={data} />
          <div className="grid-main">
            <section className="card">
              <div className="card-title">By year taken <span className="r">size</span></div>
              <Bars rows={[...data.years].reverse().map((y) => ({ label: y.year === "unknown" ? "No date" : y.year, value: y.bytes, note: `${num(y.photos + y.videos)} items` }))} />
            </section>
            <CheckCard {...props} data={data} />
          </div>
          <div className="grid-main">
            <section className="card">
              <div className="card-title">What a full backup downloads</div>
              <Bars rows={data.parts.map((p) => ({ label: { original: "Originals", live: "Live Photo videos", edited: "Edited versions", alternative: "RAW / alternates" }[p.kind] ?? p.kind, value: p.bytes, note: `${num(p.files)} files` }))} />
            </section>
            <section className="card">
              <div className="card-title">iCloud's own collections</div>
              <div className="kv">
                {COLLECTIONS.filter((c) => c in data.icloud_counts).map((c) => (
                  <div key={c} className="kv-row">
                    <span>{c}</span>
                    <span className="num">{data.icloud_counts[c] == null ? "not available" : num(data.icloud_counts[c]!)}</span>
                  </div>
                ))}
              </div>
              <p className="hint">Hidden and Recently Deleted aren't part of the library and aren't backed up.</p>
            </section>
          </div>
          {!jobs.scan.running && data.last_scan.status === "done" && <ScanCard {...props} />}
        </>
      )}

      {!status.apple_id && (
        <div className="ghost" aria-hidden="true">
          <div className="ghost-row"><i /><i /><i /><i /></div>
        </div>
      )}
    </div>
  );
}

function BackupCard({ data, jobs, active, stopJob, setPage, volumes }: Props & { data: InventoryData }) {
  const [stopping, setStopping] = useState(false);
  const dl = jobs.download;
  const p = dl.running ? dl.progress : null;
  const done = data.archived_bytes;
  const total = data.total_bytes;
  const ratio = total ? Math.min(1, done / total) : 0;
  const left = p && p.speed ? ((p.bytes_total ?? 0) - (p.bytes_done ?? 0)) / p.speed : NaN;
  const run = data.last_run;

  return (
    <section className={dl.running ? "card accent" : "card"}>
      <div className="card-title">
        Backup
        <span className="r">{dl.running ? "running now" : run ? `last run ${when(run.started_utc)}` : "not started yet"}</span>
      </div>
      <div className="bk">
        <Ring value={ratio} label="backed up" />
        <div className="bk-main">
          <div className="kvl"><span>Files</span><b className="num">{num(data.archived_files)} of {num(data.total_files)}</b></div>
          <div className="kvl"><span>Size</span><b className="num">{bytes(done)} of {bytes(total)}</b></div>
          {dl.running ? (
            <div className="kvl">
              <span>Speed</span>
              <b className="num">{p?.speed ? `${speed(p.speed)}${duration(left) ? ` · about ${duration(left)} left` : ""}` : "measuring…"}</b>
            </div>
          ) : data.failed_files ? (
            <div className="kvl"><span>To retry</span><b className="num">{num(data.failed_files)} files</b></div>
          ) : null}
          {dl.running && <ProgressBar value={p?.bytes_total ? pct(p.bytes_done ?? 0, p.bytes_total) : null} />}
          {dl.running && <div className="cur">{p?.current ? `${p.current} → ${p.volume}` : "Listing items from iCloud…"}</div>}
          <div className="actions" style={{ marginTop: 12 }}>
            {dl.running ? (
              <button className="btn sec" disabled={stopping} onClick={() => { setStopping(true); stopJob().finally(() => setStopping(false)); }}>
                {stopping ? "Stopping…" : "Stop"}
              </button>
            ) : (
              <button className="btn" disabled={!!active} onClick={() => setPage("backup")}>
                <Icon name="dl" /> {data.archived_files ? "Continue backup" : volumes.length ? "Choose and start" : "Set up backup"}
              </button>
            )}
            {volumes[0]?.online && (
              <button className="btn sec" onClick={() => api.openVolume(volumes[0].id).catch(() => undefined)}><Icon name="ext" /> Open folder</button>
            )}
          </div>
        </div>
      </div>
    </section>
  );
}

function Ring({ value, label }: { value: number; label: string }) {
  const C = 2 * Math.PI * 54;
  const shown = value > 0 && value < 0.01 ? "<1" : String(Math.floor(value * 100));
  return (
    <div className="ring" role="img" aria-label={`${shown}% ${label}`}>
      <svg viewBox="0 0 128 128">
        <defs>
          <linearGradient id="ring-g"><stop offset="0" stopColor="#30b0c7" /><stop offset="1" stopColor="#5fd4e6" /></linearGradient>
        </defs>
        <circle cx="64" cy="64" r="54" stroke="#1c2326" strokeWidth="11" fill="none" />
        <circle cx="64" cy="64" r="54" stroke="url(#ring-g)" strokeWidth="11" fill="none" strokeLinecap="round"
          strokeDasharray={C} strokeDashoffset={C * (1 - value)} style={{ transition: "stroke-dashoffset .8s" }} opacity={value > 0 ? 1 : 0} />
      </svg>
      <div className="ring-v"><div><b>{shown}%</b><span>{label}</span></div></div>
    </div>
  );
}

function ScanCard({ inv, session, jobs, active, startJob, stopJob }: Props) {
  const [stopping, setStopping] = useState(false);
  const scan = jobs.scan;
  const sp = scan.progress;
  const data = inv && inv.last_scan ? inv : null;
  const last = data?.last_scan;
  return (
    <section className={scan.running ? "card accent" : "card"}>
      <div className="card-head">
        <div>
          <div className="card-title">Library scan</div>
          <p className="hint">Lists everything in iCloud Photos so you can see what a backup needs. Downloads nothing.</p>
        </div>
        {scan.running ? (
          <button className="btn sec" disabled={stopping} onClick={() => { setStopping(true); stopJob().finally(() => setStopping(false)); }}>
            {stopping ? "Stopping…" : "Stop"}
          </button>
        ) : (
          <button className="btn" onClick={() => startJob("scan")} disabled={session.state === "checking" || session.state === "need-login" || !!active}>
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
      {!scan.running && scan.finished && scan.finished.status !== "done" && <p className="hint">{scan.finished.message}</p>}
      {scan.error && <div className="note bad">{scan.error}</div>}
      {last && !scan.running && last.status !== "done" && (
        <p className="hint muted">The last scan {when(last.started_utc)} didn't finish ({num(last.items_seen)} items listed). Scan again to finish it.</p>
      )}
      {last && !scan.running && last.status === "done" && <p className="hint muted">Last scan {when(last.started_utc)}: {num(last.items_seen)} items.</p>}
      {!data && !scan.running && <p className="hint muted">No scan yet.</p>}
    </section>
  );
}

function AccountCard({ status, session, volumes, onCheckSession, onSignIn, setPage }: Props) {
  const id = status!.apple_id!;
  const pill = { ok: ["Signed in", "ok"], "need-login": ["Sign-in needed", "warn"], checking: ["Checking…", ""], unknown: ["Not checked", ""] }[session.state];
  const how = status!.sign_in_method === "passkey" ? "Signed in with passkey" : status!.sign_in_method === "password" ? "Signed in with password" : "Signed in";
  return (
    <section className="card">
      <div className="card-title">Account</div>
      <div className="who">
        <div className="av">{id.charAt(0).toUpperCase()}</div>
        <div className="who-main">
          <b className="who-id" title={id}>{id}</b>
          <div className="small">{status!.signed_in_utc ? `${how} ${when(status!.signed_in_utc)}` : how}</div>
        </div>
        <span className={`pill ${pill[1]}`}>{pill[0]}</span>
      </div>
      <div className="actions" style={{ marginTop: 10 }}>
        {session.state === "need-login" ? (
          <button className="btn sm0" onClick={onSignIn}>Sign in</button>
        ) : (
          <button className="btn link" onClick={onCheckSession} disabled={session.state === "checking"}>Check with Apple</button>
        )}
      </div>
      <div className="card-title" style={{ marginTop: 16 }}>
        {volumes.length > 1 ? "Archive drives" : "Archive drive"}
        <span className="r"><button className="btn link" onClick={() => setPage("backup")}>{volumes.length ? "Manage" : "+ Add drive"}</button></span>
      </div>
      {volumes.length === 0 ? <p className="hint muted">No archive drive yet.</p> : volumes.slice(0, 2).map((v) => <DriveMini key={v.id} v={v} />)}
    </section>
  );
}

function DriveMini({ v }: { v: Volume }) {
  const free = v.free_bytes ?? 0;
  const keep = Math.min(free, v.keep_free_bytes);
  const room = Math.max(0, free - keep);
  const whole = v.bytes + free;
  return (
    <div className={v.online ? "dmini" : "dmini off"}>
      <span className="dest-ic"><Icon name="drive" /></span>
      <div className="dmini-main">
        <b className="dmini-path" title={v.path}>{v.path}</b>
        {v.online && whole > 0 ? (
          <>
            <div className="cap">
              <i style={{ width: `${(v.bytes / whole) * 100}%`, background: "var(--accent)" }} />
              <i style={{ width: `${(room / whole) * 100}%`, background: "#24363b" }} />
              <i style={{ width: `${(keep / whole) * 100}%`, background: "#1a2225" }} />
            </div>
            <div className="small">Arbor {bytes(v.bytes)} · room {bytes(room)} · keeping {bytes(v.keep_free_bytes)} free</div>
          </>
        ) : (
          <div className="small">Not connected · {num(v.files)} files ({bytes(v.bytes)}) stored there</div>
        )}
      </div>
    </div>
  );
}

function CheckCard({ data, jobs, active, startJob }: Props & { data: InventoryData }) {
  const c = data.last_check;
  const v = jobs.verify;
  const [err, setErr] = useState<string | null>(null);
  const good = c.checked_utc && !c.problems;
  return (
    <section className="card">
      <div className="card-title">Last check</div>
      <div className="shield">
        <span className={good ? "sh ok" : "sh"}><Icon name="shield" /></span>
        <div>
          {v.running ? (
            <b>Checking the archive… {v.progress?.files_total ? `${num(v.progress.files_done ?? 0)} of ${num(v.progress.files_total)} files` : ""}</b>
          ) : c.checked_utc ? (
            <b>{c.problems ? `${num(c.problems)} files missing or changed` : `${num(c.ok)} saved files OK`}</b>
          ) : (
            <b>{data.archived_files ? "Not checked yet" : "Nothing saved yet"}</b>
          )}
          <div className="small">
            {c.checked_utc ? `Checked ${when(c.checked_utc)}` : "Reads every saved file and compares its fingerprint."}
            {c.checked_utc && c.unchecked ? ` · ${num(c.unchecked)} newer files not checked yet` : ""}
            {c.problems ? " · they're downloaded again on the next backup run" : ""}
          </div>
        </div>
      </div>
      <div className="actions" style={{ marginTop: 14 }}>
        <button className="btn sec" disabled={!!active || !data.archived_files} onClick={() => startJob("verify").catch((e) => setErr(errorText(e)))}>
          <Icon name="check" /> Check now
        </button>
      </div>
      {err && <div className="note bad">{err}</div>}
    </section>
  );
}

function Mismatch({ data }: { data: InventoryData }) {
  const icloud = data.icloud_counts["Library"];
  if (icloud == null || icloud === data.photos + data.videos || !data.has_complete_scan) return null;
  return (
    <div className="note">
      iCloud reports {num(icloud)} items in the library; the scan listed {num(data.photos + data.videos)}. Items added or
      deleted during the scan can cause a small difference.
    </div>
  );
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
