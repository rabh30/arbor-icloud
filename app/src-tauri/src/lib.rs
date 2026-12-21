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
    let mut slot = state.running.lock().map_err(|e| e.to_string())?;
    if let Some((running, _)) = slot.as_ref() {
        return Err(format!("Wait for the current {running} to finish, or stop it first"));
    }
    let mut args = vec!["api", kind.as_str()];
    if let Some(sel) = selection.as_deref() {
        args.push("--selection");
        args.push(sel);
    }
    let mut child = command(&app, &args, true)?
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::null())
        .spawn()
        .map_err(|e| format!("Could not start: {e}"))?;
    let stdin = child.stdin.take().ok_or("No input pipe")?;
    let stdout = child.stdout.take().ok_or("No output pipe")?;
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

/// Opens a console window where the user types their password and Apple's code themselves.
/// The app never sees either.
#[tauri::command]
fn open_sign_in(app: AppHandle, apple_id: String, adp: bool) -> Result<(), String> {
    let id = apple_id.trim();
    if id.is_empty() || id.len() > 254 || id.chars().any(|c| c.is_control() || c.is_whitespace()) {
        return Err("Enter the email address of your Apple Account".into());
    }
    let mut args = vec!["login", "--apple-id", id, "--pause"];
    if adp {
        args.push("--adp");
    }
    command(&app, &args, false)?.spawn().map_err(|e| format!("Could not open the sign-in window: {e}"))?;
    Ok(())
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
            open_sign_in,
            sign_out,
            open_data_folder,
            open_volume
        ])
        .run(tauri::generate_context!())
        .expect("error while running Arbor iCloud");
}
