//! Starts, watches and stops the Python backend.

use serde::Serialize;
use std::{
    io::{BufRead, BufReader},
    os::windows::process::CommandExt,
    path::{Path, PathBuf},
    process::{Child, Command, Stdio},
    sync::Mutex,
    thread,
    time::{Duration, Instant},
};
use tauri::{AppHandle, Emitter, Manager};

const CREATE_NO_WINDOW: u32 = 0x0800_0000;
const STOP_TIMEOUT: Duration = Duration::from_secs(8);

#[derive(Clone, Serialize)]
#[serde(tag = "state", rename_all = "lowercase")]
pub enum Status {
    Starting,
    Ready { url: String, token: String },
    Failed { message: String },
}

struct Inner {
    status: Status,
    child: Option<Child>,
    /// Increases on every start, so a watcher of an old process cannot change newer state.
    generation: u64,
}

pub struct Backend(Mutex<Inner>);

impl Backend {
    pub fn new() -> Self {
        Self(Mutex::new(Inner { status: Status::Starting, child: None, generation: 0 }))
    }

    pub fn status(&self) -> Status {
        self.0.lock().unwrap().status.clone()
    }

    /// Closing stdin asks the backend to shut down cleanly; it is killed only if it does not.
    pub fn stop(&self) {
        let child = {
            let mut inner = self.0.lock().unwrap();
            inner.generation += 1;
            inner.child.take()
        };
        let Some(mut child) = child else { return };
        drop(child.stdin.take());
        let deadline = Instant::now() + STOP_TIMEOUT;
        while Instant::now() < deadline {
            if !matches!(child.try_wait(), Ok(None)) {
                return;
            }
            thread::sleep(Duration::from_millis(50));
        }
        let _ = child.kill();
        let _ = child.wait();
    }
}

pub fn start(app: &AppHandle) {
    let backend = app.state::<Backend>();
    backend.stop();
    let result = new_token().and_then(|token| Ok((spawn(&token)?, token)));
    let generation = {
        let mut inner = backend.0.lock().unwrap();
        inner.generation += 1;
        inner.generation
    };
    let (mut child, token) = match result {
        Ok(started) => started,
        Err(message) => return publish(app, generation, Status::Failed { message }),
    };
    let stdout = child.stdout.take().expect("stdout is piped");
    backend.0.lock().unwrap().child = Some(child);
    publish(app, generation, Status::Starting);

    let app = app.clone();
    thread::spawn(move || {
        for line in BufReader::new(stdout).lines().map_while(Result::ok) {
            if let Some(port) = parse_ready(&line) {
                let url = format!("http://127.0.0.1:{port}");
                publish(&app, generation, Status::Ready { url, token: token.clone() });
            }
        }
        // stdout closes when the process ends. After stop() the generation differs, so an
        // intended shutdown is not reported as a failure.
        let message = "The backend stopped unexpectedly. Details are in data/logs/backend.log.";
        publish(&app, generation, Status::Failed { message: message.into() });
    });
}

fn publish(app: &AppHandle, generation: u64, status: Status) {
    let backend = app.state::<Backend>();
    let mut inner = backend.0.lock().unwrap();
    if inner.generation == generation {
        inner.status = status.clone();
        drop(inner);
        let _ = app.emit("backend-status", status);
    }
}

fn spawn(token: &str) -> Result<Child, String> {
    let dir = backend_dir();
    let python = dir.join(".venv").join("Scripts").join("python.exe");
    if !python.exists() {
        return Err("The Python environment is missing. Run `uv sync` in the backend folder.".into());
    }
    let mut command = Command::new(python);
    command
        .args(["-m", "app"])
        .current_dir(&dir)
        .env("PAI_TOKEN", token)
        .env("PAI_STDIN_LIFELINE", "1")
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::null())
        .creation_flags(CREATE_NO_WINDOW);
    // The browser gets a copy of this program when the user connects it.
    if let Ok(relay) = std::env::current_exe().map(|exe| exe.with_file_name("personal-ai-relay.exe")) {
        command.env("PAI_RELAY", relay);
    }
    if cfg!(dev) {
        command.env("PAI_DEV", "1");
    }
    command.spawn().map_err(|error| format!("The backend could not be started: {error}"))
}

/// Development layout. Packaging (Phase 12) will bundle the backend and change this.
fn backend_dir() -> PathBuf {
    Path::new(env!("CARGO_MANIFEST_DIR")).parent().expect("desktop has a parent").join("backend")
}

fn new_token() -> Result<String, String> {
    let mut bytes = [0u8; 32];
    getrandom::fill(&mut bytes).map_err(|error| format!("No secure random data: {error}"))?;
    Ok(bytes.iter().map(|byte| format!("{byte:02x}")).collect())
}

fn parse_ready(line: &str) -> Option<u16> {
    let json: serde_json::Value = serde_json::from_str(line.strip_prefix("PAI_READY ")?).ok()?;
    json.get("port")?.as_u64()?.try_into().ok().filter(|port| *port != 0)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn ready_line_is_parsed_strictly() {
        assert_eq!(parse_ready(r#"PAI_READY {"port": 51234}"#), Some(51234));
        for bad in ["", "PAI_READY", r#"PAI_READY {"port": 0}"#, r#"PAI_READY {"port": 70000}"#,
                    r#"READY {"port": 5}"#] {
            assert_eq!(parse_ready(bad), None, "{bad}");
        }
    }

    #[test]
    fn tokens_are_long_and_unique() {
        let (a, b) = (new_token().unwrap(), new_token().unwrap());
        assert_eq!(a.len(), 64);
        assert_ne!(a, b);
    }
}
