// mano-alto desktop shell.
//
// This is a thin Tauri wrapper around the existing web app: it spawns the
// Python `server.py` (which serves both the React UI and the /api routes) and
// then opens a native window pointed at http://127.0.0.1:8800. The frontend
// uses only relative /api URLs, so loading it over localhost "just works" with
// zero backend/frontend changes. Loading over 127.0.0.1 is also a secure
// context, so the in-app WebView gets microphone access.

use std::net::TcpStream;
use std::path::PathBuf;
use std::process::{Child, Command};
use std::sync::Mutex;
use std::time::{Duration, Instant};

use tauri::{RunEvent, WebviewUrl, WebviewWindowBuilder};
const PORT: u16 = 8800;

// The server.py child we spawned, if any. Global (not just Tauri state) so the
// OS-signal handler can reach it too. None = a server was already running on
// PORT and we reused it, so we must NOT kill anything on exit.
static SERVER: Mutex<Option<Child>> = Mutex::new(None);

// Kill the server.py we spawned (and its process group, so the on-demand ASR
// daemon goes too). Idempotent: safe to call from both the signal handler and
// RunEvent::Exit.
fn shutdown_server() {
    if let Some(mut child) = SERVER.lock().unwrap().take() {
        let pid = child.id();
        // Negative pid => signal the whole process group (server.py is its own
        // group leader, see setsid below), catching child daemons too.
        #[cfg(unix)]
        unsafe {
            libc_kill(-(pid as i32), 15); // SIGTERM to the group
        }
        // Fallback / non-unix: direct kill of the child.
        let _ = child.kill();
        let _ = child.wait();
    }
}

// Minimal libc::kill binding (avoids pulling the whole libc crate for one call).
#[cfg(unix)]
extern "C" {
    #[link_name = "kill"]
    fn libc_kill(pid: i32, sig: i32) -> i32;
}

// True if something is already accepting TCP connections on 127.0.0.1:PORT.
fn port_open(port: u16) -> bool {
    let addr = format!("127.0.0.1:{port}").parse().unwrap();
    TcpStream::connect_timeout(&addr, Duration::from_millis(300)).is_ok()
}

// Repo root = where server.py lives. Default: two levels up from this crate
// (desktop/src-tauri -> desktop -> repo). Override with MANO_ALTO_DIR.
fn repo_root() -> PathBuf {
    if let Ok(dir) = std::env::var("MANO_ALTO_DIR") {
        return PathBuf::from(dir);
    }
    PathBuf::from(env!("CARGO_MANIFEST_DIR"))
        .parent()
        .and_then(|p| p.parent())
        .map(|p| p.to_path_buf())
        .expect("could not resolve repo root from CARGO_MANIFEST_DIR")
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    // Clean up on OS signals too (Ctrl-C of `tauri dev`, `kill`, SIGHUP on
    // terminal close). The normal window-close/Cmd-Q path is handled by
    // RunEvent::Exit below; this covers everything else.
    let _ = ctrlc::set_handler(|| {
        shutdown_server();
        std::process::exit(0);
    });

    tauri::Builder::default()
        .setup(|app| {
            if cfg!(debug_assertions) {
                app.handle().plugin(
                    tauri_plugin_log::Builder::default()
                        .level(log::LevelFilter::Info)
                        .build(),
                )?;
            }

            // Spawn server.py unless a server already holds the port.
            if !port_open(PORT) {
                let root = repo_root();
                let python = std::env::var("MANO_ALTO_PYTHON")
                    .unwrap_or_else(|_| "python3".to_string());
                let mut cmd = Command::new(&python);
                cmd.arg("server.py").current_dir(&root);
                // Put the server in its own process group so we can later kill
                // the whole tree (server + any ASR daemon it spawns) at once.
                #[cfg(unix)]
                unsafe {
                    use std::os::unix::process::CommandExt;
                    cmd.pre_exec(|| {
                        // setsid: become a new session/group leader.
                        if setsid() == -1 {
                            return Err(std::io::Error::last_os_error());
                        }
                        Ok(())
                    });
                }
                let child = cmd.spawn().map_err(|e| {
                    format!("failed to spawn `{python} server.py` in {root:?}: {e}")
                })?;
                SERVER.lock().unwrap().replace(child);
            }

            // Wait until the server is accepting connections (max 60s).
            let deadline = Instant::now() + Duration::from_secs(60);
            while !port_open(PORT) {
                if Instant::now() > deadline {
                    return Err(
                        "server.py did not start listening on the port within 60s".into(),
                    );
                }
                std::thread::sleep(Duration::from_millis(200));
            }

            // Open the window on the local server. Label "main" matches the
            // capability in capabilities/default.json.
            let url = format!("http://127.0.0.1:{PORT}");
            WebviewWindowBuilder::new(
                app.handle(),
                "main",
                WebviewUrl::External(url.parse().expect("valid localhost URL")),
            )
            .title("mano-alto")
            .inner_size(1100.0, 800.0)
            .build()?;

            Ok(())
        })
        .build(tauri::generate_context!())
        .expect("error while building tauri application")
        .run(|_app, event| {
            // Normal quit (window close / Cmd-Q): kill the server we spawned.
            if let RunEvent::Exit = event {
                shutdown_server();
            }
        });
}

#[cfg(unix)]
extern "C" {
    fn setsid() -> i32;
}
