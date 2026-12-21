// Typed calls to the Rust shell, which runs the Python backend. Shapes match arbor_backend/api.py.
import { invoke } from "@tauri-apps/api/core";
import { listen, type UnlistenFn } from "@tauri-apps/api/event";

export type Status = {
  ok: true;
  version: string;
  apple_id: string | null;
  library: string;
  adp_web_access: boolean;
  sign_in_method: "password" | "passkey" | null;
  signed_in_utc: string | null;
  has_session: boolean;
  password_saved: boolean;
  data_dir: string;
  data_dir_free_bytes: number;
  inventory_exists: boolean;
};

export type Session = { ok: true; trusted: boolean } | { ok: false; need: "login"; message: string };

export type Scan = {
  id: number;
  library: string;
  started_utc: string;
  finished_utc: string | null;
  status: "running" | "done" | "failed";
  items_seen: number;
  error: string | null;
};

export type Album = { id: string; path: string; items: number; bytes: number };

export type InventoryData = {
  ok: true;
  last_scan: Scan;
  has_complete_scan: boolean;
  photos: number;
  videos: number;
  photo_bytes: number;
  video_bytes: number;
  total_bytes: number;
  total_files: number;
  archived_files: number;
  archived_bytes: number;
  archived_items: number;
  failed_files: number;
  last_check: { checked_utc: string | null; ok: number; problems: number; unchecked: number };
  last_run: { started_utc: string; finished_utc: string | null; status: string } | null;
  parts: { kind: string; files: number; bytes: number }[];
  years: { year: string; photos: number; videos: number; bytes: number }[];
  albums: Album[];
  icloud_counts: Record<string, number | null>;
};
export type Inventory = { ok: true; last_scan: null } | InventoryData;

export type Volume = {
  id: string;
  label: string;
  path: string;
  online: boolean;
  keep_free_bytes: number;
  free_bytes: number | null;
  room_bytes: number | null;
  files: number;
  bytes: number;
  last_seen_utc: string | null;
};

export type Selection = {
  media: "all" | "photo" | "video";
  year_from: number | null;
  year_to: number | null;
  album_ids: string[] | null;
  parts: string[];
};

export type Plan = {
  ok: true;
  items: number;
  photos: number;
  videos: number;
  files: number;
  bytes: number;
  done_files: number;
  done_bytes: number;
  todo_files: number;
  todo_bytes: number;
  room_bytes: number;
  drives_online: number;
  drives_total: number;
};

export type JobKind = "scan" | "download" | "verify";

// Every event carries `job`. Fields depend on the job; see api.py, download.py, verify.py.
export type JobEvent = {
  job: JobKind;
  event: "start" | "progress" | "finished" | "error";
  status?: "done" | "stopped" | "drive_full" | "failed";
  message?: string | null;
  need?: "login";
  // scan
  done?: number;
  total?: number | null;
  items?: number;
  albums?: number;
  // download / verify
  files_done?: number;
  files_total?: number;
  files_failed?: number;
  bytes_done?: number;
  bytes_total?: number;
  speed?: number | null;
  current?: string;
  volume?: string;
  not_found?: number;
  ok?: number;
  missing?: number;
  changed?: number;
  offline?: number;
  problems?: { path: string; result: string }[];
};

const q = <T,>(command: string, selection?: Selection) =>
  invoke<T>("backend_query", { command, selection: selection ? JSON.stringify(selection) : null });

export const api = {
  status: () => q<Status>("status"),
  session: () => q<Session>("session"),
  inventory: () => q<Inventory>("inventory"),
  volumes: () => q<{ ok: true; volumes: Volume[] }>("volumes").then((r) => r.volumes),
  plan: (s: Selection) => q<Plan | { ok: false; message: string }>("plan", s),
  addVolume: (path: string, keepFreeGb: number) =>
    invoke<{ ok: boolean; message?: string; reconnected?: boolean }>("add_volume", { path, keepFreeGb }),
  setKeepFree: (volumeId: string, keepFreeGb: number) =>
    invoke<{ ok: boolean; message?: string }>("set_keep_free", { volumeId, keepFreeGb }),
  startJob: (kind: JobKind, selection?: Selection) =>
    invoke<void>("start_job", { kind, selection: selection ? JSON.stringify(selection) : null }),
  stopJob: () => invoke<void>("stop_job"),
  runningJob: () => invoke<JobKind | null>("running_job"),
  startLogin: (appleId: string, password: string, remember: boolean, adp: boolean) =>
    invoke<void>("start_login", { appleId, password, remember, adp }),
  loginAnswer: (answer: { code: string } | { sms: number } | { device: number }) => invoke<void>("login_answer", { answer }),
  openPasskeySignIn: (appleId: string, adp: boolean) => invoke<void>("open_passkey_sign_in", { appleId, adp }),
  closePasskeySignIn: () => invoke<void>("close_passkey_sign_in"),
  signOut: () => invoke<void>("sign_out"),
  openDataFolder: () => invoke<void>("open_data_folder"),
  openLogsFolder: () => invoke<void>("open_logs_folder"),
  openVolume: (volumeId: string) => invoke<void>("open_volume", { volumeId }),
  updateInfo: () => invoke<UpdateInfo>("update_info"),
  checkUpdate: (quiet = false) => invoke<UpdateFound | null>("check_update", { quiet }),
  downloadUpdate: () => invoke<void>("download_update"),
  installUpdate: () => invoke<void>("install_update"),
  setAutoCheck: (on: boolean) => invoke<void>("set_auto_check", { on }),
  dismissUpdated: () => invoke<void>("dismiss_updated"),
};

export type UpdateFound = { version: string; notes: string | null; date: string | null; ready: boolean };
export type UpdateInfo = {
  version: string;
  auto_check: boolean;
  last_check_utc: string | null;
  just_updated: string | null;
  just_updated_notes: string | null;
  available: UpdateFound | null;
};
export type UpdateEvent = { stage: "downloading"; got: number; total: number | null } | { stage: "ready"; version: string };

export function onUpdate(handler: (e: UpdateEvent) => void): Promise<UnlistenFn> {
  return listen<UpdateEvent>("update-event", (e) => handler(e.payload));
}

export function onJob(handler: (e: JobEvent) => void, onExit: (job: JobKind, code: number | null) => void): Promise<UnlistenFn[]> {
  return Promise.all([
    listen<JobEvent>("job-event", (e) => handler(e.payload)),
    listen<{ job: JobKind; code: number | null }>("job-exit", (e) => onExit(e.payload.job, e.payload.code)),
  ]);
}

// Password sign-in, step by step (see arbor_backend/signin.py).
export type LoginEvent = {
  job: "login";
  event: "need" | "finished" | "error";
  what?: "code" | "device" | "security_key";
  phones?: { id: number; number: string }[];
  pushed?: boolean;
  sms_sent?: boolean;
  wrong?: boolean;
  devices?: string[];
  status?: "done" | "stopped";
  trusted?: boolean;
  password_saved?: boolean;
  message?: string;
};

// Passkey sign-in in Apple's own page.
export type SigninEvent = { stage: "waiting" | "checking" | "done" | "cancelled" | "error"; message?: string; trusted?: boolean };

export function onLogin(handler: (e: LoginEvent) => void, onExit: (code: number | null) => void): Promise<UnlistenFn[]> {
  return Promise.all([
    listen<LoginEvent>("job-event", (e) => e.payload.job === "login" && handler(e.payload)),
    listen<{ job: string; code: number | null }>("job-exit", (e) => e.payload.job === "login" && onExit(e.payload.code)),
  ]);
}

export function onSignin(handler: (e: SigninEvent) => void): Promise<UnlistenFn> {
  return listen<SigninEvent>("signin-event", (e) => handler(e.payload));
}

export function errorText(e: unknown): string {
  return typeof e === "string" ? e : e instanceof Error ? e.message : JSON.stringify(e);
}
