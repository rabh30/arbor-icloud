import { useState } from "react";
import { api, errorText, type JobKind, type Status } from "../backend";
import type { SessionState } from "../App";
import type { Updates } from "../updates";
import { bytes, when } from "../format";
import { Icon } from "../icons";

type Props = {
  status: Status | null;
  session: SessionState;
  updates: Updates;
  busyJob: JobKind | null;
  onSignedOut: () => Promise<void>;
  onSignIn: () => void;
};

export function Settings({ status, session, updates, busyJob, onSignedOut, onSignIn }: Props) {
  const [confirming, setConfirming] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  if (!status) return <div className="empty">Loading…</div>;

  const signOut = async () => {
    setBusy(true);
    setError(null);
    try {
      await api.signOut();
      setConfirming(false);
      await onSignedOut();
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="stack narrow">
      <section className="card">
        <h2>Apple Account</h2>
        <div className="kv">
          <div className="kv-row"><span>Account</span><span>{status.apple_id ?? "None"}</span></div>
          <div className="kv-row"><span>Status</span><span>{session.state === "ok" ? "Signed in" : session.state === "need-login" ? "Not signed in" : "Not checked"}</span></div>
          {status.sign_in_method && (
            <div className="kv-row"><span>Signed in with</span><span>{status.sign_in_method === "passkey" ? "Passkey (in Apple's page)" : "Password and code"}{status.signed_in_utc ? `, ${when(status.signed_in_utc)}` : ""}</span></div>
          )}
          <div className="kv-row"><span>Password</span><span>{status.password_saved ? "Saved in Windows Credential Manager" : "Not saved"}</span></div>
          <div className="kv-row"><span>Advanced Data Protection</span><span>{status.adp_web_access ? "Yes (web access)" : "No"}</span></div>
        </div>
        <div className="actions" style={{ marginTop: 12 }}>
          <button className="btn" onClick={onSignIn}><Icon name="key" /> {status.apple_id ? "Sign in again" : "Sign in"}</button>
        </div>
        {status.apple_id && (
          <div className="danger">
            {!confirming ? (
              <button className="btn ghost" onClick={() => setConfirming(true)}>Sign out…</button>
            ) : (
              <>
                <p>Sign out of {status.apple_id}? Arbor forgets the saved sign-in and password. Your scan results and archive stay.</p>
                <div className="actions">
                  <button className="btn bad" disabled={busy} onClick={signOut}>{busy ? "Signing out…" : "Sign out"}</button>
                  <button className="btn ghost" onClick={() => setConfirming(false)}>Cancel</button>
                </div>
              </>
            )}
          </div>
        )}
        {error && <div className="note bad">{error}</div>}
      </section>

      <UpdatesCard updates={updates} busyJob={busyJob} />

      <section className="card">
        <h2>On this PC</h2>
        <div className="kv">
          <div className="kv-row"><span>App data</span><span className="mono">{status.data_dir}</span></div>
          <div className="kv-row"><span>Free space there</span><span className="num">{bytes(status.data_dir_free_bytes)}</span></div>
          <div className="kv-row"><span>Logs</span><span className="mono">{status.data_dir}\logs</span></div>
        </div>
        <p className="hint">
          Sign-in session, scan results, the archive record and logs. Only your Windows account can read this folder. Your
          photos are never stored here. The logs say what Arbor iCloud did (app.log), every update step (updates.log) and
          the backend's work (arbor.log). They never hold a password, a code or a sign-in cookie.
        </p>
        <div className="actions">
          <button className="btn ghost" onClick={() => api.openDataFolder().catch((e) => setError(errorText(e)))}>
            <Icon name="ext" /> Open folder
          </button>
          <button className="btn ghost" onClick={() => api.openLogsFolder().catch((e) => setError(errorText(e)))}>
            <Icon name="ext" /> Open logs
          </button>
        </div>
      </section>
    </div>
  );
}

const MB = 1024 * 1024;

function UpdatesCard({ updates, busyJob }: { updates: Updates; busyJob: JobKind | null }) {
  const { info, stage, found, got, total, error } = updates;
  const pct = total ? Math.min(100, Math.floor((got / total) * 100)) : null;
  const jobWord = busyJob ? { scan: "scan", download: "backup", verify: "check" }[busyJob] : null;

  return (
    <section className="card upd">
      <h2>Updates and about</h2>

      {info?.just_updated && (
        <div className="upd-new">
          <div className="upd-head">
            <b>Updated to {info.just_updated}</b>
            <button className="btn link sm0" onClick={updates.dismissUpdated}>Dismiss</button>
          </div>
          {info.just_updated_notes && <Notes text={info.just_updated_notes} />}
        </div>
      )}

      <div className="kv">
        <div className="kv-row"><span>This version</span><span className="num">{info?.version ?? "…"}</span></div>
        <div className="kv-row"><span>Last checked</span><span>{info?.last_check_utc ? when(info.last_check_utc) : "Not yet"}</span></div>
      </div>

      {found && ["available", "downloading", "ready", "installing"].includes(stage) && (
        <div className="upd-found">
          <div className="upd-head">
            <b>Version {found.version} is out</b>
            {found.date && <span className="hint">{found.date}</span>}
          </div>
          {found.notes && <Notes text={found.notes} />}

          {stage === "available" && (
            <div className="actions">
              <button className="btn" onClick={updates.download}><Icon name="dl" /> Get the update</button>
            </div>
          )}
          {stage === "downloading" && (
            <div className="upd-bar">
              <div className="bar">{pct == null ? <i className="indet" /> : <i style={{ width: `${pct}%` }} />}</div>
              <span className="hint num">{total ? `${(got / MB).toFixed(1)} of ${(total / MB).toFixed(1)} MB` : "Starting…"}</span>
            </div>
          )}
          {(stage === "ready" || stage === "installing") && (
            <>
              <div className="note ok"><Icon name="shield" /> Downloaded and checked: it carries the project's signature.</div>
              <div className="actions">
                <button className="btn" disabled={stage === "installing"} onClick={updates.install}>
                  {stage === "installing" ? (jobWord ? `Stopping the ${jobWord}…` : "Restarting…") : "Install and restart"}
                </button>
              </div>
              <p className="hint">
                Arbor iCloud closes, updates in a few seconds and opens again.
                {jobWord ? ` The running ${jobWord} stops cleanly first and picks up where it left off.` : ""}
              </p>
            </>
          )}
        </div>
      )}

      {!["available", "downloading", "ready", "installing"].includes(stage) && (
        <div className="actions">
          <button className="btn ghost" disabled={stage === "checking"} onClick={updates.check}>
            {stage === "checking" ? "Checking…" : "Check now"}
          </button>
          {stage === "latest" && <span className="hint ok-text">You have the latest version.</span>}
        </div>
      )}
      {error && <div className="note bad">{error}</div>}

      <label className="chk upd-auto">
        <input type="checkbox" checked={info?.auto_check ?? true} onChange={(e) => updates.setAuto(e.target.checked)} />
        <span>Check for new versions when Arbor iCloud opens, and every few hours</span>
      </label>
      <p className="hint">
        Updates come only from the project's GitHub releases, and only install if they carry the project's signature. A
        check sends nothing about you or your photos.
      </p>

      <div className="upd-about">
        <p className="hint">
          Arbor iCloud is an independent open-source project. It is not made by Apple and is not affiliated with or
          endorsed by Apple. iCloud is a trademark of Apple Inc. Your photos go only between Apple and your own drives.
          It uses icloudpd (MIT licence) to talk to iCloud.
        </p>
      </div>
    </section>
  );
}

/** Release notes (simple Markdown: ### headings, - bullets, **bold**) as plain, safe text. */
function Notes({ text }: { text: string }) {
  const blocks: { h?: string; items: string[]; p: string[] }[] = [{ items: [], p: [] }];
  for (const raw of text.split(/\r?\n/)) {
    const line = raw.replace(/\*\*|`/g, "").trim();
    if (!line) continue;
    if (/^#{1,6}\s/.test(line)) blocks.push({ h: line.replace(/^#+\s*/, ""), items: [], p: [] });
    else if (/^[-*]\s/.test(line)) blocks[blocks.length - 1].items.push(line.slice(2));
    else blocks[blocks.length - 1].p.push(line);
  }
  return (
    <div className="notes">
      {blocks.map((b, i) => (
        <div key={i}>
          {b.h && <h4>{b.h}</h4>}
          {b.p.map((p, j) => <p key={j}>{p}</p>)}
          {b.items.length > 0 && <ul>{b.items.map((it, j) => <li key={j}>{it}</li>)}</ul>}
        </div>
      ))}
    </div>
  );
}
