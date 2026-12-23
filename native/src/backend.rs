use std::fs::{self, File, OpenOptions};
use std::io::{Read, Write};
use std::net::{SocketAddr, TcpListener, TcpStream, ToSocketAddrs};
use std::path::PathBuf;
use std::process::{Child, Command, Stdio};
use std::str::FromStr;
use std::sync::Mutex;
use std::thread;
use std::time::Duration;

use tauri::path::BaseDirectory;
use tauri::{AppHandle, Emitter, Manager};

pub struct BackendProcess(pub Mutex<Option<Child>>);

const BACKEND_NAME: &str = "arxiv-mcp-backend.exe";
const BACKEND_PORT: u16 = 11236;
const BACKEND_TAG: &str = "arxiv-mcp-backend-x86_64-pc-windows-msvc.exe";
const ENV_PORT: &str = "ARXIV_MCP_PORT";
const ENV_HOST: &str = "ARXIV_MCP_HOST";
const ENV_TAURI: &str = "ARXIV_TAURI";
const ENV_DATA_DIR: &str = "ARXIV_MCP_DATA_DIR";
const HEALTH_PATH: &str = "/api/health";
#[cfg(windows)]
const CREATE_NO_WINDOW: u32 = 0x0800_0000;

fn dev_backend_path() -> Option<PathBuf> {
    if !cfg!(debug_assertions) { return None; }
    let path = PathBuf::from(env!("CARGO_MANIFEST_DIR"))
        .join("binaries").join(BACKEND_TAG);
    path.exists().then_some(path)
}

fn log_line(app: &AppHandle, message: &str) {
    eprintln!("[backend] {message}");
    if let Ok(dir) = app.path().app_log_dir() {
        let _ = fs::create_dir_all(&dir);
        let log_path = dir.join("backend-spawn.log");
        if let Ok(mut file) = OpenOptions::new().create(true).append(true).open(log_path) {
            let _ = writeln!(file, "{message}");
        }
    }
}

fn resolve_bundled_backend(app: &AppHandle) -> Result<PathBuf, String> {
    let mut tried = Vec::new();
    if let Ok(path) = app.path().resolve(BACKEND_NAME, BaseDirectory::Resource) {
        tried.push(path.display().to_string());
        if path.exists() { return Ok(path); }
    }
    let resources_path = format!("resources/{BACKEND_NAME}");
    if let Ok(path) = app.path().resolve(&resources_path, BaseDirectory::Resource) {
        tried.push(path.display().to_string());
        if path.exists() { return Ok(path); }
    }
    if let Ok(dir) = app.path().executable_dir() {
        let path = dir.join("resources").join(BACKEND_NAME);
        tried.push(path.display().to_string());
        if path.exists() { return Ok(path); }
    }
    Err(format!("bundled backend missing (tried: {})", tried.join("; ")))
}

pub fn materialize_backend(app: &AppHandle) -> Result<PathBuf, String> {
    if let Some(dev_path) = dev_backend_path() {
        log_line(app, &format!("using dev backend: {}", dev_path.display()));
        return Ok(dev_path);
    }
    let bundled = resolve_bundled_backend(app)?;
    log_line(app, &format!("using bundled backend: {}", bundled.display()));
    // Strip Windows extended-length prefix
    let s = bundled.to_string_lossy().to_string();
    let clean = s.strip_prefix("\\\\?\\").map(PathBuf::from).unwrap_or(bundled.clone());
    Ok(clean)
}

/// True if something on 127.0.0.1:port is not just bound but actually
/// answering HTTP requests - i.e. a live, healthy backend, not a zombie
/// that crashed mid-request and left the port bound with nothing behind it.
/// See advanced-memory-mcp/src-tauri/src/backend.rs for the full rationale
/// (same fix applied fleet-wide against a copied Tauri template that force-
/// killed whatever held its backend port on every launch).
fn port_holder_is_responsive(port: u16) -> bool {
    let addr = match ("127.0.0.1", port).to_socket_addrs() {
        Ok(mut addrs) => match addrs.next() {
            Some(addr) => addr,
            None => return false,
        },
        Err(_) => return false,
    };
    let mut stream = match TcpStream::connect_timeout(&addr, Duration::from_millis(500)) {
        Ok(s) => s,
        Err(_) => return false,
    };
    let _ = stream.set_read_timeout(Some(Duration::from_millis(1500)));
    let _ = stream.set_write_timeout(Some(Duration::from_millis(500)));
    let request = format!("GET {HEALTH_PATH} HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nConnection: close\r\n\r\n");
    if stream.write_all(request.as_bytes()).is_err() {
        return false;
    }
    let mut buf = [0u8; 64];
    let n = match stream.read(&mut buf) {
        Ok(n) if n > 0 => n,
        _ => return false,
    };
    String::from_utf8_lossy(&buf[..n]).split_whitespace().nth(1) == Some("200")
}

#[cfg(windows)]
fn taskkill(args: &[&str]) {
    use std::os::windows::process::CommandExt;
    let _ = Command::new("taskkill.exe")
        .args(args)
        .creation_flags(CREATE_NO_WINDOW)
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::null())
        .status();
}

/// Wait until the port can be bound; if it is taken, kill a leftover backend of this app.
///
/// Image-name only: never kill whoever owns the port (TAURI_PRODUCTION_PITFALLS.md section 15)
/// and never this app's own exe (section 16 #8). Only when the port is taken, because the same
/// exe can be another MCP client's stdio server ("Register in AI tools" in the installer).
fn free_port(port: u16) -> bool {
    for attempt in 0..240 {
        // The same bind the backend is about to do.
        if TcpListener::bind(("127.0.0.1", port)).is_ok() {
            return true;
        }
        if attempt == 0 {
            #[cfg(windows)]
            taskkill(&["/F", "/T", "/IM", BACKEND_NAME]);
        }
        thread::sleep(Duration::from_millis(500));
    }
    false
}

/// A onefile backend is two processes, so end the whole tree.
pub fn stop_managed_child(state: &BackendProcess) {
    if let Some(mut child) = state.0.lock().unwrap().take() {
        #[cfg(windows)]
        taskkill(&["/F", "/T", "/PID", &child.id().to_string()]);
        let _ = child.kill();
        let _ = child.wait();
    }
}

pub fn spawn_backend(app: AppHandle, state: &BackendProcess) -> Result<String, String> {
    stop_managed_child(state);

    // Attach to an already-healthy backend instead of killing it. A
    // genuinely dead/hung holder still gets force-killed below, unchanged.
    if port_holder_is_responsive(BACKEND_PORT) {
        log_line(
            &app,
            &format!("port {BACKEND_PORT} already serving and responsive - attaching instead of spawning a second backend"),
        );
        return Ok(format!("Attached to existing backend on port {BACKEND_PORT}"));
    }

    if !free_port(BACKEND_PORT) {
        let msg = format!("port {BACKEND_PORT} is held by another program");
        log_line(&app, &msg);
        return Err(msg);
    }

    let backend_path = materialize_backend(&app)?;
    let workdir = app.path().executable_dir().ok().unwrap_or_default();

    // Runtime state (corpus SQLite, markdown, LanceDB) lives under the
    // OS app-data dir so NSIS upgrades never wipe the depot and the
    // install folder stays read-only-clean.
    let data_dir = app
        .path()
        .app_data_dir()
        .unwrap_or_else(|_| workdir.clone());
    let _ = fs::create_dir_all(&data_dir);

    log_line(&app, &format!("spawning {} (cwd {}) on port {} (data {})", backend_path.display(), workdir.display(), BACKEND_PORT, data_dir.display()));

    let mut command = Command::new(&backend_path);
    command
        .current_dir(&workdir)
        .env(ENV_PORT, BACKEND_PORT.to_string())
        .env(ENV_HOST, "127.0.0.1")
        .env(ENV_TAURI, "1")
        .env(ENV_DATA_DIR, data_dir.to_string_lossy().to_string())
        .stdout(Stdio::null()); // stdout to NUL - pipe buffer hangs the backend

    // Redirect stderr to a file so we can see crash tracebacks
    let stderr_path = app.path().app_log_dir().ok().map(|d| {
        let _ = fs::create_dir_all(&d);
        d.join("backend-stderr.log")
    });
    if let Some(ref p) = stderr_path {
        if let Ok(f) = File::create(p) {
            command.stderr(f);
        } else {
            command.stderr(Stdio::null());
        }
    } else {
        command.stderr(Stdio::null());
    }

    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        command.creation_flags(CREATE_NO_WINDOW);
    }

    let child = command
        .spawn()
        .map_err(|e| format!("Failed to spawn {}: {e}", backend_path.display()))?;

    // Store child in managed state
    state.0.lock().unwrap().replace(child);

    // Poll backend TCP port to confirm it is actually listening (up to 3 min)
    let addr = SocketAddr::from_str(&format!("127.0.0.1:{BACKEND_PORT}")).unwrap();
    let app_health = app.clone();
    thread::spawn(move || {
        for attempt in 0..90 {
            thread::sleep(Duration::from_secs(2));
            match TcpStream::connect_timeout(&addr, Duration::from_secs(2)) {
                Ok(_) => {
                    log_line(&app_health, &format!("Backend health check PASSED on port {BACKEND_PORT} (attempt {})", attempt + 1));
                    let _ = app_health.emit("backend-status", "ready");
                    return;
                }
                Err(e) => {
                    log_line(&app_health, &format!("Backend health check: {e} (attempt {})", attempt + 1));
                }
            }
        }
        log_line(&app_health, &format!("Backend health check FAILED — not listening on port {BACKEND_PORT} after 90 attempts"));
        let _ = app_health.emit("backend-status", "error: backend not reachable");
    });

    Ok(format!("Backend starting on port {BACKEND_PORT}"))
}
