import { useEffect, useRef, useState } from "react";
import { open } from "@tauri-apps/plugin-dialog";
import { api, errorText, onLogin, onSignin, type Inventory, type LoginEvent, type Status, type Volume } from "../backend";
import { bytes } from "../format";
import { CloudToDrive, Icon, Mark } from "../icons";

type Screen = "method" | "passkey" | "password" | "code" | "device" | "key" | "folder" | "done";
const STEP: Record<Screen, number> = { method: 0, password: 0, passkey: 1, code: 1, device: 1, key: 1, folder: 2, done: 3 };
const GB = 1024 ** 3;

type Props = {
  status: Status | null;
  volumes: Volume[];
  inv: Inventory | null;
  refresh: () => Promise<Status | null>;
  onSignedIn: () => void;
  onClose: () => void;
  onScan: (() => void) | null;
};

/** The sign-in pop-up: a passkey from the iPhone (in Apple's own page), or password + code. */
export function SignInDialog({ status, volumes, inv, refresh, onSignedIn, onClose, onScan }: Props) {
  const [screen, setScreen] = useState<Screen>("method");
  const [email, setEmail] = useState(status?.apple_id ?? "");
  const [adp, setAdp] = useState(status?.adp_web_access ?? false);
  const [password, setPassword] = useState("");
  const [remember, setRemember] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [info, setInfo] = useState<string | null>(null);
  const [need, setNeed] = useState<LoginEvent | null>(null);
  const [digits, setDigits] = useState<string[]>(["", "", "", "", "", ""]);
  const [stage, setStage] = useState<"waiting" | "checking">("waiting");
  const [method, setMethod] = useState<"passkey" | "password">("passkey");
  const volumesRef = useRef(volumes);
  volumesRef.current = volumes;
  const screenRef = useRef(screen);
  screenRef.current = screen;
  const finished = useRef(false);

  const signedIn = async (how: "passkey" | "password") => {
    finished.current = true;
    setMethod(how);
    setBusy(false);
    setError(null);
    setPassword("");
    await refresh();
    onSignedIn();
    setScreen(volumesRef.current.length ? "done" : "folder");
  };

  // Password sign-in: the backend asks for what Apple wants, one step at a time.
  useEffect(() => {
    const un = onLogin(
      (e) => {
        if (e.event === "need") {
          setBusy(false);
          setNeed(e);
          if (e.what === "code") {
            setScreen("code");
            if (e.wrong) {
              setError("That code didn't work. Check it and try again.");
              setDigits(["", "", "", "", "", ""]);
            } else setError(null);
            if (e.sms_sent) setInfo("Apple sent a text message with a code.");
          } else setScreen(e.what === "device" ? "device" : "key");
        } else if (e.event === "finished" && e.status === "done") {
          signedIn("password");
        } else if (e.event === "finished") {
          setBusy(false);
          setScreen("password");
        } else if (e.event === "error") {
          finished.current = true;
          setBusy(false);
          setError(e.message ?? "The sign-in didn't work.");
          setScreen("password");
        }
      },
      () => {
        if (!finished.current && ["code", "device", "key"].includes(screenRef.current)) {
          setBusy(false);
          setError("The sign-in stopped. Try again.");
          setScreen("password");
        }
      },
    );
    return () => {
      un.then((fs) => fs.forEach((f) => f()));
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // Passkey sign-in: Apple's page in its own window; the shell reports how it went.
  useEffect(() => {
    const un = onSignin((e) => {
      if (e.stage === "waiting" || e.stage === "checking") setStage(e.stage);
      else if (e.stage === "done") signedIn("passkey");
      else if (screenRef.current === "passkey") {
        setScreen("method");
        setError(e.stage === "cancelled" ? "Apple's sign-in window was closed before the sign-in finished." : e.message ?? "The sign-in didn't work.");
      }
    });
    return () => {
      un.then((f) => f());
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const close = () => {
    if (screenRef.current === "passkey") api.closePasskeySignIn();
    if (["code", "device", "key"].includes(screenRef.current) || (screenRef.current === "password" && busy)) api.stopJob();
    onClose();
  };

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && close();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  });

  const emailOk = /^\S+@\S+\.\S+$/.test(email.trim()) || /^\+?\d{6,}$/.test(email.trim());

  const startPasskey = async () => {
    if (!emailOk) return setError("Type the email of your Apple Account first.");
    setError(null);
    setStage("waiting");
    setScreen("passkey");
    try {
      await api.openPasskeySignIn(email.trim(), adp);
    } catch (e) {
      setScreen("method");
      setError(errorText(e));
    }
  };

  const startPassword = async (ev: React.FormEvent) => {
    ev.preventDefault();
    if (!emailOk) return setError("Type the email of your Apple Account.");
    if (!password) return setError("Type your password.");
    setError(null);
    setInfo(null);
    setBusy(true);
    finished.current = false;
    try {
      await api.startLogin(email.trim(), password, remember, adp);
    } catch (e) {
      setBusy(false);
      setError(errorText(e));
    }
  };

  const sendCode = async (code: string) => {
    setBusy(true);
    setError(null);
    try {
      await api.loginAnswer({ code });
    } catch (e) {
      setBusy(false);
      setError(errorText(e));
    }
  };

  const typeDigit = (i: number, value: string, inputs: HTMLInputElement[]) => {
    const clean = value.replace(/\D/g, "");
    const next = [...digits];
    if (clean.length > 1) {
      // pasted the whole code
      clean.slice(0, 6).split("").forEach((d, k) => (next[k] = d));
    } else next[i] = clean;
    setDigits(next);
    if (clean && i < 5) inputs[Math.min(5, i + clean.length)]?.focus();
    if (next.every((d) => d)) sendCode(next.join(""));
  };

  return (
    <div className="scrim" role="dialog" aria-modal="true" aria-label="Sign in to iCloud Photos">
      <div className="pop">
        <button className="x" title="Close" aria-label="Close" onClick={close}><Icon name="x" /></button>
        <div className="welcome">
          <Mark />
          <h3>Your iCloud photos,<br />safe on your own drives.</h3>
          <p>A complete copy at full original quality, checked file by file, on as many drives as it takes.</p>
          <CloudToDrive />
          <div className="feat">
            <div><Icon name="layers" />Everything, or just photos, videos, years or albums</div>
            <div><Icon name="drive" />Fills one drive, then continues on the next</div>
            <div><Icon name="shield" />Every file fingerprinted and re-checked</div>
          </div>
        </div>

        <div className="panel">
          {screen !== "done" && (
            <div className="steps">{[0, 1, 2].map((i) => <i key={i} className={i < STEP[screen] ? "done" : i === STEP[screen] ? "cur" : ""} />)}</div>
          )}

          {screen === "method" && (
            <div className="step" key="method">
              <h4>Sign in to iCloud Photos</h4>
              <p>Arbor only reads your library. It never changes or deletes anything in iCloud.</p>
              <label className="lbl" htmlFor="si-email">Apple Account email</label>
              <input id="si-email" className="in" type="email" value={email} autoFocus autoComplete="username"
                onChange={(e) => setEmail(e.target.value)} onKeyDown={(e) => e.key === "Enter" && startPasskey()} placeholder="name@example.com" />
              <button className="btn big wide" style={{ marginTop: 14 }} onClick={startPasskey}><Icon name="key" /> Sign in with passkey</button>
              <div className="or">or</div>
              <button className="btn big sec wide" onClick={() => { setError(null); setScreen("password"); }}>Use password</button>
              <label className="chk">
                <input type="checkbox" checked={adp} onChange={(e) => setAdp(e.target.checked)} /> My account uses Advanced Data Protection
              </label>
              {adp && <p className="small">First turn on "Access iCloud Data on the Web" on your iPhone (Settings › your name › iCloud).</p>}
              {error && <div className="note bad">{error}</div>}
              <div className="fine"><Icon name="lock" /><span>Your sign-in goes only to Apple. Arbor keeps the session on this PC so you don't sign in every time.</span></div>
            </div>
          )}

          {screen === "passkey" && (
            <div className="step" key="passkey">
              <h4>{stage === "checking" ? "Almost done" : "Sign in in Apple's window"}</h4>
              <p>{stage === "checking" ? "Apple's page signed you in. If it asks whether to trust this browser, choose Trust. Arbor then checks the sign-in with Apple and closes that window." : "Arbor opened Apple's own sign-in page in a separate window. Use the passkey saved on your iPhone there."}</p>
              {stage === "waiting" && (
                <div className="howto">
                  <div><b>1</b><span>In Apple's window, type your email and choose <em>Sign in with Passkey</em>.</span></div>
                  <div><b>2</b><span>Windows shows a QR code. Scan it with your iPhone's Camera app.</span></div>
                  <div><b>3</b><span>Confirm with Face ID on the iPhone. This window continues by itself.</span></div>
                </div>
              )}
              <div className="wait"><span className="spin" />{stage === "checking" ? "Checking with Apple…" : "Waiting for Apple's window… Bluetooth must be on, on both devices."}</div>
              {stage === "waiting" && <p className="small" style={{ marginTop: 12 }}>No passkey? Apple's window also takes your password and code.</p>}
              <div className="actions between">
                <button className="btn link" onClick={() => { api.closePasskeySignIn(); setScreen("method"); }}>← Other ways to sign in</button>
                {stage === "waiting" && <button className="btn sec" onClick={() => api.openPasskeySignIn(email.trim(), adp)}>Show Apple's window</button>}
              </div>
            </div>
          )}

          {screen === "password" && (
            <form className="step" key="password" onSubmit={startPassword}>
              <h4>Sign in with password</h4>
              <p>Then Apple sends a code to your iPhone.</p>
              <label className="lbl" htmlFor="si-email2">Apple Account email</label>
              <input id="si-email2" className="in" type="email" value={email} autoComplete="username" onChange={(e) => setEmail(e.target.value)} disabled={busy} />
              <label className="lbl" htmlFor="si-pass">Password</label>
              <input id="si-pass" className="in" type="password" value={password} autoFocus autoComplete="current-password" onChange={(e) => setPassword(e.target.value)} disabled={busy} />
              <label className="chk">
                <input type="checkbox" checked={remember} onChange={(e) => setRemember(e.target.checked)} disabled={busy} /> Remember me (saved in Windows Credential Manager)
              </label>
              {error && <div className="note bad">{error}</div>}
              <div className="actions between">
                <button type="button" className="btn link" onClick={() => { setError(null); setScreen("method"); }} disabled={busy}>← Back</button>
                <button type="submit" className="btn big" disabled={busy}>{busy ? <><span className="spin dark" /> Signing in…</> : "Continue"}</button>
              </div>
            </form>
          )}

          {screen === "code" && (
            <div className="step" key="code">
              <h4>Enter the code from your iPhone</h4>
              <p>{need?.pushed === false && need?.phones?.length ? "Get a code by text message below." : "Apple showed a 6-digit code on your Apple devices."}</p>
              <CodeBoxes digits={digits} onType={typeDigit} disabled={busy} />
              {info && !error && <p className="small ok-text">{info}</p>}
              {error && <div className="note bad">{error}</div>}
              {busy && <div className="wait"><span className="spin" />Checking the code…</div>}
              {!!need?.phones?.length && (
                <div className="texts">
                  <span className="small">No code?</span>
                  {need.phones.map((p) => (
                    <button key={p.id} className="btn link" disabled={busy} onClick={() => { setInfo(null); api.loginAnswer({ sms: p.id }); }}>
                      Text me at {p.number}
                    </button>
                  ))}
                </div>
              )}
              <div className="actions between">
                <button className="btn link" onClick={() => { api.stopJob(); setError(null); setScreen("password"); }}>← Back</button>
                <button className="btn big" disabled={busy || digits.some((d) => !d)} onClick={() => sendCode(digits.join(""))}>Verify</button>
              </div>
            </div>
          )}

          {screen === "device" && (
            <div className="step" key="device">
              <h4>Where should Apple send the code?</h4>
              <p>Your account uses two-step verification.</p>
              <div className="choices-list">
                {(need?.devices ?? []).map((d, i) => (
                  <button key={d} className="btn sec wide" onClick={() => { api.loginAnswer({ device: i }); }}>{d}</button>
                ))}
              </div>
            </div>
          )}

          {screen === "key" && (
            <div className="step center" key="key">
              <div className="faceid"><Icon name="key" /></div>
              <h4>Touch your security key</h4>
              <p>Plug in one of the security keys on your Apple Account and touch it.</p>
              <div className="wait centered"><span className="spin" />Waiting for the key…</div>
            </div>
          )}

          {screen === "folder" && <FolderStep volumes={volumes} inv={inv} refresh={refresh} onDone={() => setScreen("done")} />}

          {screen === "done" && (
            <div className="step center" key="done">
              <div className="okmark"><svg viewBox="0 0 24 24"><path d="M5 12l5 5 9-10" /></svg></div>
              <h4>You're all set</h4>
              <p>Signed in as {status?.apple_id ?? email} {method === "passkey" ? "with your passkey" : "with your password"}.
                {onScan ? " Next, Arbor lists your library so you can choose what to back up. It downloads nothing yet." : ""}</p>
              <div className="actions column">
                {onScan ? (
                  <>
                    <button className="btn big wide" onClick={() => { onScan(); onClose(); }}>Scan my library</button>
                    <button className="btn link" onClick={onClose}>Later</button>
                  </>
                ) : (
                  <button className="btn big wide" onClick={onClose}>Go to Overview</button>
                )}
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}

function CodeBoxes({ digits, onType, disabled }: { digits: string[]; onType: (i: number, v: string, inputs: HTMLInputElement[]) => void; disabled: boolean }) {
  const refs = useRef<HTMLInputElement[]>([]);
  useEffect(() => {
    if (!disabled && digits.every((d) => !d)) refs.current[0]?.focus();
  }, [digits, disabled]);
  return (
    <div className="codes">
      {digits.map((d, i) => (
        <input
          key={i}
          ref={(el) => { if (el) refs.current[i] = el; }}
          value={d}
          inputMode="numeric"
          autoComplete={i === 0 ? "one-time-code" : "off"}
          aria-label={`Digit ${i + 1}`}
          disabled={disabled}
          onChange={(e) => onType(i, e.target.value, refs.current)}
          onKeyDown={(e) => {
            if (e.key === "Backspace" && !d && i > 0) refs.current[i - 1]?.focus();
          }}
        />
      ))}
    </div>
  );
}

function FolderStep({ volumes, inv, refresh, onDone }: { volumes: Volume[]; inv: Inventory | null; refresh: () => Promise<unknown>; onDone: () => void }) {
  const [keep, setKeep] = useState(10);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const v = volumes[0];
  const library = inv && inv.last_scan ? inv.total_bytes : null;

  const choose = async () => {
    setError(null);
    const picked = await open({ directory: true, title: "Choose a folder for the archive (a new, empty folder on an external drive is best)" });
    if (typeof picked !== "string") return;
    setBusy(true);
    try {
      const r = await api.addVolume(picked, keep);
      if (!r.ok) setError(r.message ?? "Couldn't use that folder");
      await refresh();
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(false);
    }
  };

  const finish = async () => {
    if (v && Math.round(v.keep_free_bytes / GB) !== keep) {
      await api.setKeepFree(v.id, keep).catch(() => undefined);
      await refresh();
    }
    onDone();
  };

  const free = v?.free_bytes ?? 0;
  const kept = Math.min(free, keep * GB);
  const room = Math.max(0, free - kept);

  return (
    <div className="step" key="folder">
      <h4>Where should backups go?</h4>
      <p>Pick a folder on an external drive. Add more drives later if this one fills up.</p>
      <div className="dest">
        <span className="dest-ic"><Icon name="drive" /></span>
        <div className="dest-main">
          <div className="dest-path">{v ? v.path : "No folder chosen yet"}</div>
          <div className="small">{v ? (v.online ? `${bytes(v.free_bytes)} free` : "Not connected") : "Photos are saved as Year\\Month\\name"}</div>
        </div>
        <button className="btn sec" onClick={choose} disabled={busy}>{v ? "Add another…" : "Choose…"}</button>
      </div>
      {v && v.online && free > 0 && (
        <>
          <div className="meter">
            <i style={{ width: `${(room / free) * 100}%`, background: "var(--accent)" }} />
            <i style={{ width: `${(kept / free) * 100}%`, background: "#1e5260" }} />
          </div>
          <div className="legend">
            <span style={{ color: "var(--accent2)" }}>Room for Arbor {bytes(room)}</span>
            {library != null && <span>Your library {bytes(library)}</span>}
            <span>Kept free {bytes(kept)}</span>
          </div>
        </>
      )}
      <label className="slider">
        Keep free
        <input type="range" min={0} max={100} value={keep} onChange={(e) => setKeep(Number(e.target.value))} />
        <b className="num">{keep} GB</b>
      </label>
      {error && <div className="note bad">{error}</div>}
      <div className="actions between">
        <button className="btn link" onClick={onDone}>Skip for now</button>
        <button className="btn big" onClick={finish} disabled={!v || busy}>Finish</button>
      </div>
    </div>
  );
}
