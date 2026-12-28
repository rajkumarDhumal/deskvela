//! Started by the browser for our extension. Copies messages between the extension and the app, and
//! decides nothing. Both sides use the same framing: four bytes with the length, then JSON.
//!
//! It is a program of its own because it runs as long as the browser does, and Windows does not let
//! a running program be replaced.

#![windows_subsystem = "windows"]

use std::env;
use std::fs;
use std::io::{self, Read, Write};
use std::net::{Ipv4Addr, TcpStream};
use std::path::{Path, PathBuf};
use std::process::exit;
use std::sync::{Arc, Mutex};
use std::thread;
use std::time::Duration;

const RETRY: Duration = Duration::from_secs(2);
const ANSWER: Duration = Duration::from_secs(5);

fn main() {
    // Always read, or the end of the browser would go unnoticed. The extension has nothing to say
    // before the app has spoken, so what comes earlier is dropped.
    let to_app: Arc<Mutex<Option<TcpStream>>> = Arc::default();
    let target = to_app.clone();
    thread::spawn(move || {
        let mut buffer = vec![0; 64 * 1024];
        while let Ok(count @ 1..) = io::stdin().read(&mut buffer) {
            if let Some(app) = target.lock().unwrap().as_mut() {
                if app.write_all(&buffer[..count]).is_err() {
                    break;
                }
            }
        }
        exit(0); // the browser closed the connection, also while the app is not running
    });
    let file = link_file();
    let app = loop {
        match read_link(&file).and_then(|link| connect(&link)) {
            Some(stream) => break stream,
            None => thread::sleep(RETRY),
        }
    };
    if let Ok(writer) = app.try_clone() {
        *to_app.lock().unwrap() = Some(writer);
        let _ = copy(app);
    }
}

/// Where the running app says how to reach it. A test uses a folder of its own, which only a browser
/// that the test started knows.
fn link_file() -> PathBuf {
    let own = env::var_os("PAI_DATA_DIR").map(PathBuf::from);
    let home = || PathBuf::from(env::var_os("LOCALAPPDATA").unwrap_or_default()).join("PersonalAI");
    own.unwrap_or_else(home).join("browser.json")
}

struct Link {
    port: u16,
    ours: String,
    theirs: String,
}

fn read_link(file: &Path) -> Option<Link> {
    let json: serde_json::Value = serde_json::from_slice(&fs::read(file).ok()?).ok()?;
    let text = |name: &str| json.get(name)?.as_str().map(str::to_owned);
    Some(Link {
        port: json.get("port")?.as_u64()?.try_into().ok()?,
        ours: text("relay")?,
        theirs: text("app")?,
    })
}

/// Both sides prove that they know the file. If the app crashed, another program may have its port.
fn connect(link: &Link) -> Option<TcpStream> {
    let mut stream = TcpStream::connect((Ipv4Addr::LOCALHOST, link.port)).ok()?;
    stream.set_nodelay(true).ok()?;
    stream.set_read_timeout(Some(ANSWER)).ok()?;
    stream.write_all(link.ours.as_bytes()).ok()?;
    let mut answer = vec![0; link.theirs.len()];
    stream.read_exact(&mut answer).ok()?;
    stream.set_read_timeout(None).ok()?;
    (answer == link.theirs.as_bytes()).then_some(stream)
}

/// Ends when the app closes. The extension then starts a new relay, which waits for the app.
fn copy(mut app: TcpStream) -> io::Result<()> {
    let mut to_browser = io::stdout().lock();
    let mut buffer = vec![0; 64 * 1024];
    loop {
        match app.read(&mut buffer)? {
            0 => return Ok(()),
            count => {
                to_browser.write_all(&buffer[..count])?;
                to_browser.flush()?;
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::net::TcpListener;

    fn app_that_answers(answer: &'static str) -> Link {
        let listener = TcpListener::bind((Ipv4Addr::LOCALHOST, 0)).unwrap();
        let port = listener.local_addr().unwrap().port();
        thread::spawn(move || {
            let (mut stream, _) = listener.accept().unwrap();
            let mut key = [0; 4];
            stream.read_exact(&mut key).unwrap();
            assert_eq!(&key, b"ours");
            stream.write_all(answer.as_bytes()).unwrap();
        });
        Link { port, ours: "ours".into(), theirs: "theirs".into() }
    }

    #[test]
    fn only_the_app_that_knows_the_file_is_accepted() {
        assert!(connect(&app_that_answers("theirs")).is_some());
        assert!(connect(&app_that_answers("others")).is_none());
        assert!(connect(&app_that_answers("the")).is_none());
    }

    #[test]
    fn a_missing_or_damaged_file_means_that_the_app_is_not_running() {
        let file = env::temp_dir().join(format!("pai-relay-test-{}.json", std::process::id()));
        assert!(read_link(&file).is_none());
        for bad in ["", "{}", r#"{"port": 70000, "relay": "a", "app": "b"}"#] {
            fs::write(&file, bad).unwrap();
            assert!(read_link(&file).is_none(), "{bad}");
        }
        fs::write(&file, r#"{"port": 5, "relay": "a", "app": "b"}"#).unwrap();
        assert_eq!(read_link(&file).unwrap().port, 5);
        fs::remove_file(&file).unwrap();
    }
}
