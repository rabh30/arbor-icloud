//! The desktop shell. It runs the Python backend (bundled as resources/backend/arbor-backend.exe,
//! or `python -m arbor_backend` from the dev venv) and passes its JSON to the window. The window
//! can only call the commands below; it can't run anything else.

use serde_json::Value;
use std::io::{BufRead, BufReader, Write};
use std::path::PathBuf;
use std::process::{ChildStdin, Command, Stdio};
use std::sync::Mutex;
use tauri::{AppHandle, Emitter, Manager, State};

#[cfg(windows)]
use std::os::windows::process::CommandExt;
#[cfg(windows)]
const CREATE_NO_WINDOW: u32 = 0x0800_0000;
#[cfg(windows)]
const CREATE_NEW_CONSOLE: u32 = 0x0000_0010;

/// How to start the backend: a program plus the arguments that come before ours.
struct Backend {
    program: PathBuf,
    prefix: Vec<String>,
}

/// The running long job (scan, download or verify): its kind and stdin ("stop" ends it cleanly).
#[derive(Default)]
struct Job {
    running: Mutex<Option<(String, ChildStdin)>>,
}

fn find_backend(app: &AppHandle) -> Result<Backend, String> {
    if let Ok(p) = std::env::var("ARBOR_PYTHON") {
        return Ok(Backend { program: PathBuf::from(p), prefix: vec!["-m".into(), "arbor_backend".into()] });
    }
    if let Ok(res) = app.path().resource_dir() {
        let exe = res.join("backend").join("arbor-backend.exe");
        if exe.exists() {
            return Ok(Backend { program: exe, prefix: vec![] });
        }
    }
    // Building from source: the backend's virtual environment in this checkout.
    let venv = PathBuf::from(env!("CARGO_MANIFEST_DIR"))
        .join("..").join("..").join("backend").join(".venv").join("Scripts").join("python.exe");
    if venv.exists() {
        return Ok(Backend { program: venv, prefix: vec!["-m".into(), "arbor_backend".into()] });
    }
    Err("Arbor's backend is missing. Reinstall Arbor iCloud.".into())
}

fn command(app: &AppHandle, args: &[&str], hidden: bool) -> Result<Command, String> {
    let backend = app.state::<Result<Backend, String>>();
    let backend = backend.inner().as_ref().map_err(|e| e.clone())?;
    let mut c = Command::new(&backend.program);
    c.args(&backend.prefix).args(args);
    #[cfg(windows)]
    c.creation_flags(if hidden { CREATE_NO_WINDOW } else { CREATE_NEW_CONSOLE });
    #[cfg(not(windows))]
    let _ = hidden;
    Ok(c)
}

fn last_json_line(out: &std::process::Output) -> Result<Value, String> {
    let text = String::from_utf8_lossy(&out.stdout);
    match text.lines().rev().find(|l| !l.trim().is_empty()) {
        Some(line) => serde_json::from_str(line).map_err(|e| format!("Unreadable answer from the backend: {e}")),
        None => {
            let err = String::from_utf8_lossy(&out.stderr);
            let last = err.lines().rev().find(|l| !l.trim().is_empty()).unwrap_or("no details");
            Err(format!("The backend stopped without an answer ({last})"))
        }
    }
}

async fn run_api(app: AppHandle, args: Vec<String>) -> Result<Value, String> {
    tauri::async_runtime::spawn_blocking(move || -> Result<Value, String> {
        let mut full = vec!["api".to_string()];
        full.extend(args);
        let refs: Vec<&str> = full.iter().map(String::as_str).collect();
        let out = command(&app, &refs, true)?.stdin(Stdio::null()).output().map_err(|e| e.to_string())?;
        last_json_line(&out)
    })
    .await
    .map_err(|e| e.to_string())?
}

/// Quick questions: status, session (asks Apple whether the sign-in still works), inventory,
/// volumes, plan (what a selection would download).
#[tauri::command]
async fn backend_query(app: AppHandle, command: String, selection: Option<String>) -> Result<Value, String> {
    if !matches!(command.as_str(), "status" | "session" | "inventory" | "volumes" | "plan") {
        return Err(format!("Unknown command {command}"));
    }
    let mut args = vec![command];
    if let Some(sel) = selection {
        args.push("--selection".into());
        args.push(sel);
    }
    run_api(app, args).await
}

#[tauri::command]
async fn add_volume(app: AppHandle, path: String, keep_free_gb: f64) -> Result<Value, String> {
    run_api(app, vec!["add-volume".into(), "--path".into(), path, "--keep-free-gb".into(), keep_free_gb.to_string()]).await
}

#[tauri::command]
async fn set_keep_free(app: AppHandle, volume_id: String, keep_free_gb: f64) -> Result<Value, String> {
    run_api(app, vec!["set-keep-free".into(), "--volume-id".into(), volume_id, "--keep-free-gb".into(), keep_free_gb.to_string()]).await
}

#[tauri::command]
fn start_job(app: AppHandle, state: State<'_, Job>, kind: String, selection: Option<String>) -> Result<(), String> {
    if !matches!(kind.as_str(), "scan" | "download" | "verify") {
        return Err(format!("Unknown job {kind}"));
    }
    let mut args = vec!["api".to_string(), kind.clone()];
    if let Some(sel) = selection {
        args.push("--selection".into());
        args.push(sel);
    }
    spawn_job(app, &state, kind, args, None)
}

/// Signs in with the Apple Account password, inside the app. The password goes to the backend
/// through its stdin (never the command line); Apple's code follows with `login_answer`.
#[tauri::command]
fn start_login(app: AppHandle, state: State<'_, Job>, apple_id: String, password: String, remember: bool, adp: bool) -> Result<(), String> {
    let id = valid_apple_id(&apple_id)?;
    if password.is_empty() {
        return Err("Type your Apple Account password".into());
    }
    let first = serde_json::json!({ "apple_id": id, "password": password, "remember": remember, "adp": adp });
    spawn_job(app, &state, "login".into(), vec!["api".into(), "login".into()], Some(first.to_string()))
}

/// Passes the user's answer to the running sign-in: {"code": "123456"}, {"sms": id} or {"device": n}.
#[tauri::command]
fn login_answer(state: State<'_, Job>, answer: Value) -> Result<(), String> {
    let ok = match &answer {
        Value::Object(m) if m.len() == 1 => {
            m.get("code").is_some_and(Value::is_string) || m.get("sms").is_some_and(Value::is_i64) || m.get("device").is_some_and(Value::is_u64)
        }
        _ => false,
    };
    if !ok {
        return Err("Unexpected answer".into());
    }
    let mut slot = state.running.lock().map_err(|e| e.to_string())?;
    match slot.as_mut() {
        Some((kind, stdin)) if kind == "login" => {
            writeln!(stdin, "{answer}").and_then(|_| stdin.flush()).map_err(|e| e.to_string())
        }
        _ => Err("The sign-in has ended. Start it again.".into()),
    }
}

fn valid_apple_id(apple_id: &str) -> Result<&str, String> {
    let id = apple_id.trim();
    if id.is_empty() || id.len() > 254 || id.chars().any(|c| c.is_control() || c.is_whitespace()) {
        return Err("Enter the email address of your Apple Account".into());
    }
    Ok(id)
}

fn spawn_job(app: AppHandle, state: &State<'_, Job>, kind: String, args: Vec<String>, first_line: Option<String>) -> Result<(), String> {
    let mut slot = state.running.lock().map_err(|e| e.to_string())?;
    if let Some((running, _)) = slot.as_ref() {
        return Err(format!("Wait for the current {running} to finish, or stop it first"));
    }
    let refs: Vec<&str> = args.iter().map(String::as_str).collect();
    let mut child = command(&app, &refs, true)?
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::null())
        .spawn()
        .map_err(|e| format!("Could not start: {e}"))?;
    let mut stdin = child.stdin.take().ok_or("No input pipe")?;
    let stdout = child.stdout.take().ok_or("No output pipe")?;
    if let Some(line) = first_line {
        writeln!(stdin, "{line}").and_then(|_| stdin.flush()).map_err(|e| e.to_string())?;
    }
    *slot = Some((kind.clone(), stdin));
    std::thread::spawn(move || {
        for line in BufReader::new(stdout).lines().map_while(Result::ok) {
            if let Ok(mut event) = serde_json::from_str::<Value>(&line) {
                if let Some(obj) = event.as_object_mut() {
                    obj.insert("job".into(), Value::String(kind.clone()));
                }
                let _ = app.emit("job-event", event);
            }
        }
        let code = child.wait().ok().and_then(|s| s.code());
        if let Ok(mut slot) = app.state::<Job>().running.lock() {
            slot.take();
        }
        let _ = app.emit("job-exit", serde_json::json!({ "job": kind, "code": code }));
    });
    Ok(())
}

#[tauri::command]
fn stop_job(state: State<'_, Job>) -> Result<(), String> {
    let mut slot = state.running.lock().map_err(|e| e.to_string())?;
    if let Some((_, stdin)) = slot.as_mut() {
        stdin.write_all(b"stop\n").map_err(|e| e.to_string())?;
        stdin.flush().map_err(|e| e.to_string())?;
    }
    Ok(())
}

#[tauri::command]
fn running_job(state: State<'_, Job>) -> Option<String> {
    state.running.lock().ok().and_then(|s| s.as_ref().map(|(k, _)| k.clone()))
}

const APPLE_SIGNIN: &str = "apple-signin";

fn is_apple_host(host: &str) -> bool {
    let host = host.trim_start_matches('.').to_ascii_lowercase();
    ["apple.com", "icloud.com", "apple.com.cn", "icloud.com.cn"]
        .iter()
        .any(|d| host == *d || host.ends_with(&format!(".{d}")))
}

/// Opens Apple's own iCloud sign-in page in a separate, private window, where the user signs in
/// the way Apple offers (a passkey from their iPhone: Windows shows the QR code). Arbor never
/// sees a password or the passkey; once Apple has signed the page in, its session cookies go to
/// the backend (through stdin), the window closes, and Apple is asked whether they work.
/// That window can only show Apple's sites and can't call any of Arbor's commands.
#[tauri::command]
async fn open_passkey_sign_in(app: AppHandle, apple_id: String, adp: bool) -> Result<(), String> {
    // async: on Windows, creating a window from a synchronous command deadlocks.
    let id = valid_apple_id(&apple_id)?.to_string();
    if let Some(w) = app.get_webview_window(APPLE_SIGNIN) {
        let _ = w.set_focus();
        return Ok(());
    }
    let url = tauri::Url::parse("https://www.icloud.com/").map_err(|e| e.to_string())?;
    let mut builder = tauri::WebviewWindowBuilder::new(&app, APPLE_SIGNIN, tauri::WebviewUrl::External(url))
        .title("Sign in to iCloud (Apple's page)")
        .inner_size(560.0, 760.0)
        .min_inner_size(420.0, 560.0)
        .incognito(true)
        .on_navigation(|url| url.scheme() == "https" && url.host_str().is_some_and(is_apple_host));
    if let Some(main) = app.get_webview_window("main") {
        builder = builder.parent(&main).map_err(|e| e.to_string())?;
    }
    let window = builder.build().map_err(|e| format!("Could not open Apple's sign-in page: {e}"))?;
    let _ = app.emit("signin-event", serde_json::json!({ "stage": "waiting" }));

    std::thread::spawn(move || {
        let started = std::time::Instant::now();
        let mut seen_at: Option<std::time::Instant> = None;
        loop {
            std::thread::sleep(std::time::Duration::from_millis(1500));
            let Some(w) = app.get_webview_window(APPLE_SIGNIN) else {
                let _ = app.emit("signin-event", serde_json::json!({ "stage": "cancelled" }));
                return;
            };
            if started.elapsed() > std::time::Duration::from_secs(15 * 60) {
                let _ = w.close();
                let _ = app.emit("signin-event", serde_json::json!({ "stage": "error", "message": "The sign-in took too long. Try again." }));
                return;
            }
            let Ok(cookies) = w.cookies() else { continue };
            let signed_in = ["X-APPLE-WEBAUTH-TOKEN", "X-APPLE-WEBAUTH-USER"]
                .iter()
                .all(|name| cookies.iter().any(|c| c.name() == *name && !c.value().is_empty()));
            if !signed_in {
                seen_at = None;
                continue;
            }
            // Let iCloud finish setting its cookies (it signs into its services right after). After
            // a password, Apple may still ask "Trust this browser?": give that a moment, since a
            // trusted sign-in lasts longer.
            if seen_at.is_none() {
                let _ = app.emit("signin-event", serde_json::json!({ "stage": "checking" }));
            }
            let first = *seen_at.get_or_insert_with(std::time::Instant::now);
            let trusted = cookies.iter().any(|c| c.name() == "X-APPLE-WEBAUTH-HSA-TRUST" && !c.value().is_empty());
            let wait = if trusted { 3 } else { 25 };
            if first.elapsed() < std::time::Duration::from_secs(wait) {
                continue;
            }
            let list: Vec<Value> = cookies
                .iter()
                .filter(|c| c.domain().is_some_and(is_apple_host))
                .map(|c| {
                    serde_json::json!({
                        "name": c.name(), "value": c.value(), "domain": c.domain(),
                        "path": c.path().unwrap_or("/"), "secure": c.secure().unwrap_or(false),
                        "http_only": c.http_only().unwrap_or(false),
                        "expires": c.expires_datetime().map(|t| t.unix_timestamp()),
                    })
                })
                .collect();
            let _ = w.close();
            let _ = app.emit("signin-event", serde_json::json!({ "stage": "checking" }));
            let request = serde_json::json!({ "apple_id": id, "adp": adp, "cookies": list });
            let result = run_with_input(&app, &["api", "import-web-session"], &request.to_string());
            let event = match result {
                Ok(v) if v["ok"] == true => serde_json::json!({ "stage": "done", "trusted": v["trusted"] }),
                Ok(v) => serde_json::json!({ "stage": "error", "message": v["message"] }),
                Err(e) => serde_json::json!({ "stage": "error", "message": e }),
            };
            let _ = app.emit("signin-event", event);
            return;
        }
    });
    let _ = window.set_focus();
    Ok(())
}

/// Closes Apple's sign-in window, if open (the sign-in is then cancelled).
#[tauri::command]
fn close_passkey_sign_in(app: AppHandle) {
    if let Some(w) = app.get_webview_window(APPLE_SIGNIN) {
        let _ = w.close();
    }
}

/// Runs a backend command that reads one JSON line from stdin; returns its last JSON line.
fn run_with_input(app: &AppHandle, args: &[&str], input: &str) -> Result<Value, String> {
    let mut child = command(app, args, true)?
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .spawn()
        .map_err(|e| e.to_string())?;
    {
        let mut stdin = child.stdin.take().ok_or("No input pipe")?;
        writeln!(stdin, "{input}").map_err(|e| e.to_string())?;
    }
    let out = child.wait_with_output().map_err(|e| e.to_string())?;
    last_json_line(&out)
}

#[tauri::command]
async fn sign_out(app: AppHandle) -> Result<(), String> {
    tauri::async_runtime::spawn_blocking(move || -> Result<(), String> {
        let out = command(&app, &["logout"], true)?.stdin(Stdio::null()).output().map_err(|e| e.to_string())?;
        if out.status.success() { Ok(()) } else { Err("Signing out did not finish".into()) }
    })
    .await
    .map_err(|e| e.to_string())?
}

fn data_dir() -> Result<PathBuf, String> {
    match std::env::var("ARBOR_DATA_DIR") {
        Ok(d) => Ok(PathBuf::from(d)),
        Err(_) => Ok(PathBuf::from(std::env::var("LOCALAPPDATA").map_err(|e| e.to_string())?).join("Arbor iCloud")),
    }
}

fn explore(dir: PathBuf) -> Result<(), String> {
    if !dir.is_dir() {
        return Err("That folder isn't available right now".into());
    }
    Command::new("explorer.exe").arg(dir).spawn().map_err(|e| e.to_string())?;
    Ok(())
}

/// Opens Arbor's own data folder in File Explorer.
#[tauri::command]
fn open_data_folder() -> Result<(), String> {
    explore(data_dir()?)
}

/// Opens one archive drive's folder in File Explorer (only folders Arbor knows as archive drives).
#[tauri::command]
async fn open_volume(app: AppHandle, volume_id: String) -> Result<(), String> {
    let vols = run_api(app, vec!["volumes".into()]).await?;
    let path = vols["volumes"]
        .as_array()
        .and_then(|v| v.iter().find(|x| x["id"] == volume_id.as_str()))
        .and_then(|x| x["path"].as_str())
        .ok_or("Unknown archive drive")?;
    explore(PathBuf::from(path))
}

pub fn run() {
    tauri::Builder::default()
        .plugin(tauri_plugin_dialog::init())
        .plugin(tauri_plugin_updater::Builder::new().build())
        .plugin(tauri_plugin_process::init())
        .manage(Job::default())
        .setup(|app| {
            let backend = find_backend(app.handle());
            app.manage(backend);
            Ok(())
        })
        .invoke_handler(tauri::generate_handler![
            backend_query,
            add_volume,
            set_keep_free,
            start_job,
            stop_job,
            running_job,
            start_login,
            login_answer,
            open_passkey_sign_in,
            close_passkey_sign_in,
            sign_out,
            open_data_folder,
            open_volume
        ])
        .run(tauri::generate_context!())
        .expect("error while running Arbor iCloud");
}
