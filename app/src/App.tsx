import { useCallback, useEffect, useRef, useState } from "react";
import { getCurrentWindow } from "@tauri-apps/api/window";
import { useUpdates } from "./updates";
import { api, errorText, onJob, type Inventory, type JobEvent, type JobKind, type Status, type Volume } from "./backend";
import { Overview } from "./pages/Overview";
import { Backup } from "./pages/Backup";
import { Albums } from "./pages/Albums";
import { Settings } from "./pages/Settings";
import { SignInDialog } from "./pages/SignInDialog";
import { Icon, Mark } from "./icons";

export type Page = "overview" | "backup" | "albums" | "settings";
export type SessionState = { state: "unknown" | "checking" | "ok" | "need-login"; message?: string };
export type JobView = { running: boolean; progress: JobEvent | null; finished: JobEvent | null; error: string | null };
export type Jobs = Record<JobKind, JobView>;

const idle: JobView = { running: false, progress: null, finished: null, error: null };

const PAGES: { id: Page; label: string; icon: Parameters<typeof Icon>[0]["name"] }[] = [
  { id: "overview", label: "Overview", icon: "dash" },
  { id: "backup", label: "Backup", icon: "dl" },
  { id: "albums", label: "Albums", icon: "stack" },
];
const SETTINGS = { id: "settings" as Page, label: "Settings", icon: "set" as const };

export default function App() {
  const [page, setPage] = useState<Page>("overview");
  const [rail, setRail] = useState(false);
  const [status, setStatus] = useState<Status | null>(null);
  const [inv, setInv] = useState<Inventory | null>(null);
  const [volumes, setVolumes] = useState<Volume[]>([]);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [session, setSession] = useState<SessionState>({ state: "unknown" });
  const [jobs, setJobs] = useState<Jobs>({ scan: idle, download: idle, verify: idle });
  const updates = useUpdates();
  const [signIn, setSignIn] = useState(false);
  const askedOnce = useRef(false);
  const sessionRef = useRef(session);
  sessionRef.current = session;

  const active = (Object.keys(jobs) as JobKind[]).find((k) => jobs[k].running) ?? null;

  const checkSession = useCallback(async () => {
    setSession({ state: "checking" });
    try {
      const s = await api.session();
      setSession(s.ok ? { state: "ok" } : { state: "need-login", message: s.message });
    } catch (e) {
      setSession({ state: "unknown", message: errorText(e) });
    }
  }, []);

  const refresh = useCallback(async () => {
    try {
      const [s, i, v] = await Promise.all([api.status(), api.inventory(), api.volumes()]);
      setStatus(s);
      setInv(i);
      setVolumes(v);
      setLoadError(null);
      return s;
    } catch (e) {
      setLoadError(errorText(e));
      return null;
    }
  }, []);

  useEffect(() => {
    refresh().then((s) => {
      if (s?.apple_id && s.has_session) checkSession();
      else if (s) {
        setSession({ state: "need-login" });
        // First start (or signed out): the sign-in pop-up opens by itself, once.
        if (!askedOnce.current) {
          askedOnce.current = true;
          setSignIn(true);
        }
      }
    });
    api.runningJob().then((k) => k && (k as string) !== "login" && setJobs((j) => ({ ...j, [k as JobKind]: { ...idle, running: true } })));
  }, [refresh, checkSession]);

  // Coming back to the window (e.g. from the sign-in window or after plugging in a drive): reload.
  useEffect(() => {
    const un = getCurrentWindow().onFocusChanged(({ payload: focused }) => {
      if (!focused) return;
      refresh().then((s) => {
        const cur = sessionRef.current.state;
        if (s?.apple_id && s.has_session && cur === "unknown") checkSession();
      });
    });
    return () => {
      un.then((f) => f());
    };
  }, [refresh, checkSession]);

  useEffect(() => {
    const handle = (e: JobEvent) => {
      if ((e.job as string) === "login") return; // the sign-in pop-up handles those
      setJobs((j) => {
        const cur = j[e.job];
        if (e.event === "start" || e.event === "progress") return { ...j, [e.job]: { ...cur, running: true, progress: e, error: null } };
        if (e.event === "finished") return { ...j, [e.job]: { ...cur, running: false, finished: e } };
        if (e.need === "login") {
          setSession({ state: "need-login" });
          return { ...j, [e.job]: { ...cur, running: false, error: "Sign in first." } };
        }
        return { ...j, [e.job]: { ...cur, running: false, error: e.message ?? "Something went wrong" } };
      });
    };
    const un = onJob(handle, (job) => {
      if ((job as string) === "login") return;
      setJobs((j) => ({ ...j, [job]: { ...j[job], running: false } }));
      refresh();
    });
    // Refresh counts now and then while a backup runs.
    const timer = window.setInterval(() => {
      api.runningJob().then((k) => {
        if (k === "download") api.inventory().then(setInv).catch(() => undefined);
      });
    }, 15000);
    return () => {
      un.then((fs) => fs.forEach((f) => f()));
      window.clearInterval(timer);
    };
  }, [refresh]);

  const startJob = async (kind: JobKind, selection?: Parameters<typeof api.startJob>[1]) => {
    setJobs((j) => ({ ...j, [kind]: { running: true, progress: null, finished: null, error: null } }));
    try {
      await api.startJob(kind, selection);
    } catch (e) {
      setJobs((j) => ({ ...j, [kind]: { ...j[kind], running: false, error: errorText(e) } }));
    }
  };

  const title = [...PAGES, SETTINGS].find((p) => p.id === page)!.label;
  const props = { status, inv, volumes, session, jobs, active, startJob, stopJob: api.stopJob, refresh, setPage };

  return (
    <div className={rail ? "app rail" : "app"}>
      <aside className="side">
        <div className="brand">
          <Mark />
          <span className="brand-name">Arbor iCloud</span>
          <button className="icon-btn" title={rail ? "Show sidebar" : "Shrink sidebar"} onClick={() => setRail(!rail)}>
            <Icon name="side" />
          </button>
        </div>
        <nav className="nav">
          {PAGES.map((p) => (
            <button key={p.id} className={page === p.id ? "ni on" : "ni"} onClick={() => { setPage(p.id); refresh(); }} title={p.label}>
              <Icon name={p.icon} />
              <span>{p.label}</span>
              {p.id === "backup" && active === "download" && <i className="live-dot" />}
            </button>
          ))}
          <div className="grow" />
          <button className={page === "settings" ? "ni on" : "ni"} onClick={() => { setPage("settings"); refresh(); }} title={SETTINGS.label}>
            <Icon name="set" />
            <span>{SETTINGS.label}</span>
          </button>
          <UpdatePill updates={updates} onOpen={() => setPage("settings")} />
        </nav>
        <div className="acct" title={status?.apple_id ?? "Not signed in"}>
          <span className={`dot ${session.state === "ok" ? "ok" : session.state === "need-login" ? "warn" : ""}`} />
          <span className="acct-id">{status?.apple_id ?? "Not signed in"}</span>
        </div>
      </aside>

      <div className="mainwrap">
        <header className="top">
          <div>
            <div className="crumb">Arbor iCloud</div>
            <h1>{title}</h1>
          </div>
          <div className="top-right">
            {active && (
              <div className="chip live">
                <i className="blink" />
                {{ scan: "Scanning", download: "Backing up", verify: "Checking" }[active]}
                {active === "download" && inv && inv.last_scan && inv.total_bytes ? ` · ${Math.floor((inv.archived_bytes / inv.total_bytes) * 100)}%` : ""}
              </div>
            )}
          </div>
        </header>
        <main className="main">
          {loadError && (
            <div className="note bad stack-gap">
              <b>The backend didn't answer.</b> {loadError}
              <button className="btn ghost sm" onClick={refresh}>Try again</button>
            </div>
          )}
          {page === "overview" && <Overview {...props} onCheckSession={checkSession} onSignIn={() => setSignIn(true)} />}
          {page === "backup" && <Backup {...props} />}
          {page === "albums" && <Albums inv={inv} />}
          {page === "settings" && (
            <Settings
              status={status}
              session={session}
              updates={updates}
              busyJob={active}
              onSignIn={() => setSignIn(true)}
              onSignedOut={async () => {
                setSession({ state: "need-login" });
                await refresh();
              }}
            />
          )}
        </main>
      </div>
      {signIn && (
        <SignInDialog
          status={status}
          volumes={volumes}
          inv={inv}
          refresh={refresh}
          onSignedIn={() => setSession({ state: "ok" })}
          onClose={() => setSignIn(false)}
          onScan={inv && inv.last_scan && inv.has_complete_scan ? null : () => startJob("scan")}
        />
      )}
    </div>
  );
}

/** Under Settings, on every page (like Arbor): a new version, its download, or what just changed. */
function UpdatePill({ updates, onOpen }: { updates: ReturnType<typeof useUpdates>; onOpen: () => void }) {
  const { stage, found, got, total, info } = updates;
  let text: string | null = null;
  if (stage === "available" && found) text = `Version ${found.version} is out`;
  else if (stage === "downloading") text = total ? `Downloading · ${Math.floor((got / total) * 100)}%` : "Downloading…";
  else if (stage === "ready" && found) text = `Update ready · ${found.version}`;
  else if (stage === "installing") text = "Installing…";
  else if (info?.just_updated) text = `Updated to ${info.just_updated}`;
  if (!text) return null;
  return (
    <button className={`upill ${info?.just_updated && !found ? "done" : ""}`} onClick={onOpen} title={text}>
      <i />
      <span>{text}</span>
    </button>
  );
}

export type PageProps = {
  status: Status | null;
  inv: Inventory | null;
  volumes: Volume[];
  session: SessionState;
  jobs: Jobs;
  active: JobKind | null;
  startJob: (kind: JobKind, selection?: Parameters<typeof api.startJob>[1]) => Promise<void>;
  stopJob: () => Promise<void>;
  refresh: () => Promise<Status | null>;
  setPage: (p: Page) => void;
};
