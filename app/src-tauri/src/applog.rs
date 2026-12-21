//! Arbor iCloud's own logs, kept in its data folder (%LOCALAPPDATA%\Arbor iCloud\logs), like Arbor:
//! app.log (what the app did: starts, jobs, sign-ins), updates.log (checking, downloading and
//! installing updates) and crash.log. The backend writes arbor.log there too.
//! Never a password, a code or a cookie: callers pass plain status lines only.

use std::io::Write;
use std::path::PathBuf;
use std::time::{SystemTime, UNIX_EPOCH};

const MAX_BYTES: u64 = 2_000_000;

/// %LOCALAPPDATA%\Arbor iCloud, or ARBOR_DATA_DIR (the same rule as the backend's paths.py).
pub fn data_dir() -> Option<PathBuf> {
    if let Ok(d) = std::env::var("ARBOR_DATA_DIR") {
        return Some(PathBuf::from(d));
    }
    std::env::var("LOCALAPPDATA").ok().map(|l| PathBuf::from(l).join("Arbor iCloud"))
}

pub fn logs_dir() -> Option<PathBuf> {
    data_dir().map(|d| d.join("logs"))
}

/// Appends one line to logs\<name>.log. A log over 2 MB moves to <name>.old.log first.
pub fn write(name: &str, message: &str) {
    let Some(dir) = logs_dir() else { return };
    if std::fs::create_dir_all(&dir).is_err() {
        return;
    }
    let path = dir.join(format!("{name}.log"));
    if std::fs::metadata(&path).is_ok_and(|m| m.len() > MAX_BYTES) {
        let _ = std::fs::rename(&path, dir.join(format!("{name}.old.log")));
    }
    if let Ok(mut f) = std::fs::OpenOptions::new().create(true).append(true).open(&path) {
        let line = message.replace(['\r', '\n'], " ");
        let _ = writeln!(f, "{} {line}", utc(' '));
    }
}

/// Panics go to crash.log (and still reach the default handler).
pub fn catch_panics() {
    let previous = std::panic::take_hook();
    std::panic::set_hook(Box::new(move |info| {
        write("crash", &format!("Arbor iCloud {} stopped: {info}", env!("CARGO_PKG_VERSION")));
        previous(info);
    }));
}

/// The time now in UTC: "2026-12-21 15:04:05Z" (sep ' ') or "2026-12-21T15:04:05Z" (sep 'T').
pub fn utc(sep: char) -> String {
    let secs = SystemTime::now().duration_since(UNIX_EPOCH).map(|d| d.as_secs()).unwrap_or(0);
    let (days, rem) = ((secs / 86_400) as i64, secs % 86_400);
    // Days since 1970-01-01 to a civil date (Howard Hinnant's algorithm).
    let z = days + 719_468;
    let era = z.div_euclid(146_097);
    let doe = z - era * 146_097;
    let yoe = (doe - doe / 1_460 + doe / 36_524 - doe / 146_096) / 365;
    let doy = doe - (365 * yoe + yoe / 4 - yoe / 100);
    let mp = (5 * doy + 2) / 153;
    let d = doy - (153 * mp + 2) / 5 + 1;
    let m = if mp < 10 { mp + 3 } else { mp - 9 };
    let y = yoe + era * 400 + i64::from(m <= 2);
    format!("{y:04}-{m:02}-{d:02}{sep}{:02}:{:02}:{:02}Z", rem / 3600, rem % 3600 / 60, rem % 60)
}

#[cfg(test)]
mod tests {
    #[test]
    fn utc_looks_right() {
        let t = super::utc('T');
        assert_eq!(t.len(), 20);
        assert!(t.starts_with("20") && t.ends_with('Z') && &t[10..11] == "T");
    }
}
