import { useState } from "react";
import { check, type Update } from "@tauri-apps/plugin-updater";
import { relaunch } from "@tauri-apps/plugin-process";
import { api, errorText, type Status } from "../backend";
import type { SessionState } from "../App";
import { bytes, when } from "../format";
import { Icon } from "../icons";

type Props = {
  status: Status | null;
  session: SessionState;
  update: Update | null;
  setUpdate: (u: Update | null) => void;
  onSignedOut: () => Promise<void>;
  onSignIn: () => void;
};

export function Settings({ status, session, update, setUpdate, onSignedOut, onSignIn }: Props) {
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

      <Updates version={status.version} update={update} setUpdate={setUpdate} />

      <section className="card">
        <h2>On this PC</h2>
        <div className="kv">
          <div className="kv-row"><span>App data</span><span className="mono">{status.data_dir}</span></div>
          <div className="kv-row"><span>Free space there</span><span className="num">{bytes(status.data_dir_free_bytes)}</span></div>
        </div>
        <p className="hint">Sign-in session, scan results, the archive record and logs. Only your Windows account can read this folder. Your photos are never stored here.</p>
        <div className="actions">
          <button className="btn ghost" onClick={() => api.openDataFolder().catch((e) => setError(errorText(e)))}>
            <Icon name="ext" /> Open folder
          </button>
        </div>
      </section>

      <section className="card">
        <h2>About</h2>
        <p className="hint">
          Arbor iCloud is an independent open-source project. It is not made by Apple and is not affiliated with or
          endorsed by Apple. iCloud is a trademark of Apple Inc. Your photos go only between Apple and your own drives.
          It uses icloudpd (MIT licence) to talk to iCloud.
        </p>
      </section>
    </div>
  );
}

function Updates({ version, update, setUpdate }: { version: string; update: Update | null; setUpdate: (u: Update | null) => void }) {
  const [state, setState] = useState<"idle" | "checking" | "none" | "downloading" | "error">("idle");
  const [message, setMessage] = useState<string | null>(null);
  const [got, setGot] = useState(0);
  const [total, setTotal] = useState(0);

  const checkNow = async () => {
    setState("checking");
    setMessage(null);
    try {
      const u = await check();
      setUpdate(u);
      setState(u ? "idle" : "none");
    } catch (e) {
      setState("error");
      setMessage(errorText(e));
    }
  };

  const install = async () => {
    if (!update) return;
    setState("downloading");
    try {
      await update.downloadAndInstall((ev) => {
        if (ev.event === "Started") setTotal(ev.data.contentLength ?? 0);
        if (ev.event === "Progress") setGot((g) => g + ev.data.chunkLength);
      });
      await relaunch();
    } catch (e) {
      setState("error");
      setMessage(errorText(e));
    }
  };

  return (
    <section className="card">
      <h2>Updates</h2>
      <div className="kv">
        <div className="kv-row"><span>This version</span><span className="num">{version}</span></div>
      </div>
      {update ? (
        <>
          <div className="note ok">Version {update.version} is available.{update.body ? ` ${update.body}` : ""}</div>
          <div className="actions" style={{ marginTop: 10 }}>
            <button className="btn" disabled={state === "downloading"} onClick={install}>
              {state === "downloading" ? `Downloading… ${total ? Math.round((got / total) * 100) + "%" : ""}` : "Install and restart"}
            </button>
          </div>
          <p className="hint">Stop any running backup first; it continues where it stopped after the restart.</p>
        </>
      ) : (
        <div className="actions" style={{ marginTop: 10 }}>
          <button className="btn ghost" disabled={state === "checking"} onClick={checkNow}>
            {state === "checking" ? "Checking…" : "Check for updates"}
          </button>
          {state === "none" && <span className="hint ok-text">You have the latest version.</span>}
        </div>
      )}
      {state === "error" && <div className="note bad">Couldn't check for updates: {message}</div>}
      <p className="hint">Updates come from the project's GitHub releases and are only installed if they carry the project's signature.</p>
    </section>
  );
}
