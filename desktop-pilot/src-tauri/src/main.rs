#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

mod auth_http;
mod calibration;
mod inbox;
mod video;
mod video_timeline;
use serde_json::{json, Value};
use std::{
    collections::HashMap,
    io::{BufRead, BufReader, Seek, SeekFrom, Write},
    mem::{offset_of, size_of, zeroed},
    net::TcpListener,
    os::windows::{
        io::{AsRawHandle, FromRawHandle, OwnedHandle},
        process::CommandExt,
    },
    path::{Path, PathBuf},
    process::{Child, Command, Stdio},
    sync::{
        atomic::{AtomicBool, Ordering},
        mpsc, Arc, Mutex,
    },
    time::{Duration, Instant, SystemTime},
};
use tauri::{ipc::InvokeBody, path::BaseDirectory, Manager};
use tempfile::NamedTempFile;
use windows_sys::Win32::{
    Foundation::{ERROR_INSUFFICIENT_BUFFER, NO_ERROR},
    NetworkManagement::IpHelper::{
        GetExtendedTcpTable, MIB_TCPROW_OWNER_PID, MIB_TCPTABLE_OWNER_PID, MIB_TCP_STATE_LISTEN,
        TCP_TABLE_OWNER_PID_LISTENER,
    },
    Networking::WinSock::AF_INET,
    System::JobObjects::{
        AssignProcessToJobObject, CreateJobObjectW, JobObjectExtendedLimitInformation,
        SetInformationJobObject, JOBOBJECT_EXTENDED_LIMIT_INFORMATION,
        JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE,
    },
    System::Threading::CREATE_NO_WINDOW,
};

const PORT: u16 = 18780;
const ADDRESS: &str = "127.0.0.1:18780";
const MAX_UPLOAD_BYTES: u64 = 640 * 1024 * 1024;
const MAX_PENDING_UPLOADS: usize = 4;
const PENDING_UPLOAD_TTL: Duration = Duration::from_secs(15 * 60);
const ORPHAN_UPLOAD_MIN_AGE: Duration = Duration::from_secs(10 * 60);
const UPLOAD_TEMP_PREFIX: &str = "taticanalytics-upload-";

struct Spring {
    child: Child,
    _job: OwnedHandle,
    secret: Arc<auth_http::Secret>,
}

impl Drop for Spring {
    fn drop(&mut self) {
        let _ = self.child.kill();
        let _ = self.child.wait();
    }
}

fn strip_verbatim_prefix(path: &Path) -> PathBuf {
    let text = path.to_string_lossy();
    if let Some(stripped) = text.strip_prefix(r"\\?\") {
        if !stripped.starts_with("UNC\\") {
            return PathBuf::from(stripped);
        }
    }
    path.to_path_buf()
}

fn resolve_java(app: &tauri::AppHandle) -> Result<PathBuf, String> {
    let bundled = strip_verbatim_prefix(
        &app.path()
            .resolve("jre/bin/java.exe", BaseDirectory::Resource)
            .map_err(|error| format!("Falha ao resolver runtime Java embutido: {error}"))?,
    );
    if bundled.is_file() {
        return Ok(bundled);
    }
    #[cfg(not(dev))]
    {
        Err(format!(
            "Runtime Java embutido não encontrado: {}",
            bundled.display()
        ))
    }
    #[cfg(dev)]
    {
        Ok(std::env::var_os("JAVA_HOME")
            .map(|home| PathBuf::from(home).join("bin/java.exe"))
            .unwrap_or_else(|| PathBuf::from("java.exe")))
    }
}

fn parse_tcp_listener_owner(bytes: &[u8], expected_pid: u32) -> Result<(), String> {
    if bytes.len() < size_of::<u32>() {
        return Err(format!("Tabela TCP inválida para a porta {PORT}"));
    }
    let count = u32::from_ne_bytes(bytes[..4].try_into().expect("4-byte count")) as usize;
    let table_offset = offset_of!(MIB_TCPTABLE_OWNER_PID, table);
    let row_size = size_of::<MIB_TCPROW_OWNER_PID>();
    let required = count
        .checked_mul(row_size)
        .and_then(|rows_bytes| table_offset.checked_add(rows_bytes))
        .ok_or_else(|| format!("Contagem inválida na tabela TCP para a porta {PORT}"))?;
    if bytes.len() < required {
        return Err(format!(
            "Tabela TCP truncada para a porta {PORT} ({count} entradas)"
        ));
    }
    let loopback = u32::from_ne_bytes([127, 0, 0, 1]);
    let mut expected_found = false;
    let mut foreign_pid = None;
    for index in 0..count {
        let offset = table_offset + index * row_size;
        let row = unsafe {
            std::ptr::read_unaligned(bytes.as_ptr().add(offset).cast::<MIB_TCPROW_OWNER_PID>())
        };
        let port = u16::from_be((row.dwLocalPort & 0xFFFF) as u16);
        if port == PORT && row.dwState == MIB_TCP_STATE_LISTEN as u32 {
            if row.dwLocalAddr == loopback && row.dwOwningPid == expected_pid {
                expected_found = true;
            } else {
                foreign_pid = Some(row.dwOwningPid);
            }
        }
    }
    if let Some(pid) = foreign_pid {
        return Err(format!(
            "AUTH_FAILED: Porta {PORT} ocupada por outro processo (PID {pid})"
        ));
    }
    if expected_found {
        Ok(())
    } else {
        Err(format!(
            "AUTH_FAILED: Serviço Spring (PID {expected_pid}) não está escutando em {ADDRESS}"
        ))
    }
}

fn verify_listener_owner(expected_pid: u32) -> Result<(), String> {
    let mut size: u32 = 0;
    let mut buffer: Vec<u8> = Vec::new();
    for _ in 0..4 {
        let ptr = if buffer.is_empty() {
            std::ptr::null_mut()
        } else {
            buffer.as_mut_ptr().cast()
        };
        let status = unsafe {
            GetExtendedTcpTable(
                ptr,
                &mut size,
                0,
                AF_INET as u32,
                TCP_TABLE_OWNER_PID_LISTENER,
                0,
            )
        };
        if status == NO_ERROR {
            return parse_tcp_listener_owner(
                &buffer[..(size as usize).min(buffer.len())],
                expected_pid,
            );
        }
        if status == ERROR_INSUFFICIENT_BUFFER {
            buffer.resize(size as usize, 0);
            continue;
        }
        return Err(format!(
            "Falha ao ler tabela TCP para a porta {PORT} (código {status})"
        ));
    }
    Err(format!(
        "Tabela TCP cresceu além do limite de tentativas para a porta {PORT}"
    ))
}

fn start_spring(jar: &Path, java: &Path) -> Result<Spring, String> {
    drop(TcpListener::bind(ADDRESS).map_err(|error| format!("Porta 18780 indisponível: {error}"))?);
    let job = unsafe {
        let handle = CreateJobObjectW(std::ptr::null(), std::ptr::null());
        if handle.is_null() {
            return Err(std::io::Error::last_os_error().to_string());
        }
        let job = OwnedHandle::from_raw_handle(handle);
        let mut limits: JOBOBJECT_EXTENDED_LIMIT_INFORMATION = zeroed();
        limits.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE;
        if SetInformationJobObject(
            handle,
            JobObjectExtendedLimitInformation,
            (&limits as *const JOBOBJECT_EXTENDED_LIMIT_INFORMATION).cast(),
            size_of::<JOBOBJECT_EXTENDED_LIMIT_INFORMATION>() as u32,
        ) == 0
        {
            return Err(std::io::Error::last_os_error().to_string());
        }
        job
    };
    if !jar.is_file() {
        return Err(format!("JAR do Spring não encontrado: {}", jar.display()));
    }
    let secret = Arc::new(auth_http::Secret::generate()?);
    let mut cmd = Command::new(java);
    cmd.current_dir(jar.parent().expect("Spring resource directory"))
        .arg("-Dfile.encoding=UTF-8")
        .arg("-Dtaticanalytics.server.handshake-stdin=true")
        .arg("-jar")
        .arg(jar)
        .args([
            "--server.address=127.0.0.1",
            "--server.port=18780",
            "--spring.output.ansi.enabled=never",
            "--taticanalytics.cors.allowed-origins=http://127.0.0.1:14730",
        ])
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .creation_flags(CREATE_NO_WINDOW);
    #[cfg(not(dev))]
    {
        for key in [
            "JDK_JAVA_OPTIONS",
            "JAVA_TOOL_OPTIONS",
            "_JAVA_OPTIONS",
            "CLASSPATH",
        ] {
            cmd.env_remove(key);
        }
        for (key, _) in std::env::vars_os() {
            if let Some(name) = key.to_str() {
                let upper = name.to_ascii_uppercase();
                if upper.starts_with("SPRING_")
                    || upper.starts_with("SERVER_")
                    || upper.starts_with("MANAGEMENT_")
                    || upper.starts_with("LOGGING_")
                    || upper.starts_with("TATICANALYTICS_CORS_")
                {
                    cmd.env_remove(&key);
                }
            }
        }
    }
    let child = cmd
        .spawn()
        .map_err(|error| format!("Falha ao iniciar Java: {error}"))?;
    let mut spring = Spring {
        child,
        _job: job,
        secret,
    };
    if unsafe {
        AssignProcessToJobObject(spring._job.as_raw_handle(), spring.child.as_raw_handle())
    } == 0
    {
        return Err(format!(
            "Falha ao vincular Java à janela: {}",
            std::io::Error::last_os_error()
        ));
    }
    if let Some(mut stdin) = spring.child.stdin.take() {
        let write_result = spring.secret.write_hex_line(&mut stdin);
        drop(stdin);
        if let Err(error) = write_result {
            drop(spring);
            return Err(format!(
                "Falha ao entregar segredo ao serviço local: {error}"
            ));
        }
    } else {
        drop(spring);
        return Err("Pipe de entrada do serviço local indisponível".into());
    }
    let (ready, wait) = mpsc::channel();
    let stdout = spring.child.stdout.take().expect("stdout piped");
    let stderr = spring.child.stderr.take().expect("stderr piped");
    let diagnostics = std::thread::spawn(move || {
        let mut last = String::new();
        for line in BufReader::new(stderr).lines().map_while(Result::ok) {
            eprintln!("{line}");
            last = line;
        }
        last
    });
    std::thread::spawn(move || {
        let mut ready = Some(ready);
        for line in BufReader::new(stdout).lines().map_while(Result::ok) {
            eprintln!("{line}");
            if line.contains("Tomcat started on port 18780") {
                if let Some(signal) = ready.take() {
                    let _ = signal.send(());
                }
            }
        }
    });
    if let Err(error) = wait.recv_timeout(Duration::from_secs(30)) {
        drop(spring);
        let details = diagnostics.join().unwrap_or_default();
        return Err(format!(
            "Spring não iniciou na porta 18780: {error}. {details}"
        ));
    }
    if let Err(error) = verify_listener_owner(spring.child.id()) {
        drop(spring);
        return Err(error);
    }
    Ok(spring)
}

struct Backend {
    spring: Mutex<Option<Spring>>,
}

struct PendingUpload {
    file: NamedTempFile,
    file_name: String,
    metadata: Value,
    written: u64,
    cancelled: Arc<AtomicBool>,
    last_activity: Instant,
}

#[derive(Default)]
struct PendingUploads {
    items: Mutex<HashMap<String, PendingUpload>>,
    cancel_flags: Mutex<HashMap<String, Arc<AtomicBool>>>,
}

impl PendingUploads {
    fn expire_abandoned(&self) {
        let now = Instant::now();
        let mut expired = Vec::new();
        if let Ok(mut items) = self.items.lock() {
            items.retain(|id, upload| {
                let keep = now.duration_since(upload.last_activity) < PENDING_UPLOAD_TTL;
                if !keep {
                    upload.cancelled.store(true, Ordering::Relaxed);
                    expired.push(id.clone());
                }
                keep
            });
        }
        if !expired.is_empty() {
            if let Ok(mut flags) = self.cancel_flags.lock() {
                for id in expired {
                    flags.remove(&id);
                }
            }
        }
    }

    fn cancel(&self, upload_id: &str) -> Result<(), String> {
        let removed_pending = self
            .items
            .lock()
            .map_err(|e| e.to_string())?
            .remove(upload_id);
        if let Some(upload) = removed_pending {
            upload.cancelled.store(true, Ordering::Relaxed);
            self.cancel_flags
                .lock()
                .map_err(|e| e.to_string())?
                .remove(upload_id);
        } else if let Some(flag) = self
            .cancel_flags
            .lock()
            .map_err(|e| e.to_string())?
            .get(upload_id)
            .cloned()
        {
            flag.store(true, Ordering::Relaxed);
        }
        Ok(())
    }

    fn take_for_sending(&self, upload_id: &str) -> Result<PendingUpload, String> {
        self.items
            .lock()
            .map_err(|e| e.to_string())?
            .remove(upload_id)
            .ok_or_else(|| "Envio não encontrado ou cancelado".to_string())
    }

    fn finish_sending(&self, upload_id: &str) {
        if let Ok(mut flags) = self.cancel_flags.lock() {
            flags.remove(upload_id);
        }
    }
}

fn cleanup_orphan_uploads() {
    let now = SystemTime::now();
    if let Ok(entries) = std::fs::read_dir(std::env::temp_dir()) {
        for entry in entries.flatten() {
            if let Some(name) = entry.file_name().to_str() {
                if name.starts_with(UPLOAD_TEMP_PREFIX) {
                    let is_old = entry
                        .metadata()
                        .and_then(|m| m.modified())
                        .ok()
                        .and_then(|mtime| now.duration_since(mtime).ok())
                        .is_some_and(|age| age >= ORPHAN_UPLOAD_MIN_AGE);
                    if is_old {
                        let _ = std::fs::remove_file(entry.path());
                    }
                }
            }
        }
    }
}

fn validate_library_id(id: &str) -> Result<(), String> {
    if id.is_empty()
        || id.len() > 64
        || !id
            .bytes()
            .all(|b| b.is_ascii_alphanumeric() || b == b'_' || b == b'-')
    {
        return Err("Identificador de partida inválido".into());
    }
    Ok(())
}

fn ensure_spring(
    app: &tauri::AppHandle,
    backend: &Backend,
) -> Result<Arc<auth_http::Secret>, String> {
    let mut spring = backend.spring.lock().map_err(|error| error.to_string())?;
    if let Some(process) = spring.as_mut() {
        if process
            .child
            .try_wait()
            .map_err(|error| error.to_string())?
            .is_some()
        {
            *spring = None;
        }
    }
    if spring.is_none() {
        let jar = strip_verbatim_prefix(
            &app.path()
                .resolve("spring.jar", BaseDirectory::Resource)
                .map_err(|error| error.to_string())?,
        );
        let java = resolve_java(app)?;
        *spring = Some(start_spring(&jar, &java)?);
    }
    let process = spring.as_ref().expect("spring started");
    verify_listener_owner(process.child.id())?;
    Ok(Arc::clone(&process.secret))
}

fn percent_encode(input: &str) -> String {
    let mut out = String::with_capacity(input.len());
    for byte in input.bytes() {
        if byte.is_ascii_alphanumeric() || matches!(byte, b'-' | b'_' | b'.' | b'~') {
            out.push(byte as char);
        } else {
            out.push_str(&format!("%{byte:02X}"));
        }
    }
    out
}

// Largest frame range the positions view may request, matching the Java limit.
const MAX_FRAME_WINDOW: u32 = 300;

// Closed list of analytics routes: the WebView supplies only a view name and numbers.
fn analytics_path(
    view: &str,
    player: Option<i32>,
    from: Option<u32>,
    to: Option<u32>,
) -> Result<(String, Option<String>), String> {
    let invalid = || Err("Consulta inválida".into());
    match (view, player, from, to) {
        (
            "players" | "ball-in-play" | "possession/teams" | "possession/players",
            None,
            None,
            None,
        ) => Ok((view.to_owned(), None)),
        ("stats" | "heatmap", Some(id), None, None) => Ok((format!("player/{id}/{view}"), None)),
        ("frames", None, Some(from), Some(to))
            if from >= 1 && to >= from && to - from < MAX_FRAME_WINDOW && to <= i32::MAX as u32 =>
        {
            Ok((view.to_owned(), Some(format!("from={from}&to={to}"))))
        }
        _ => invalid(),
    }
}

#[tauri::command]
async fn analytics(
    app: tauri::AppHandle,
    player: Option<i32>,
    match_id: Option<String>,
    radius: Option<f64>,
    from: Option<u32>,
    to: Option<u32>,
    view: String,
) -> Result<Value, String> {
    let (path, window) = analytics_path(&view, player, from, to)?;
    tauri::async_runtime::spawn_blocking(move || {
        let backend = app.state::<Backend>();
        let secret = ensure_spring(&app, &backend)?;
        let mut query = Vec::new();
        query.extend(window);
        if let Some(id) = match_id {
            query.push(format!("matchId={}", percent_encode(&id)));
        }
        if let Some(r) = radius {
            query.push(format!("radius={r}"));
        }
        let target = if query.is_empty() {
            format!("/api/v1/analytics/{path}")
        } else {
            format!("/api/v1/analytics/{path}?{}", query.join("&"))
        };
        let response = auth_http::send_request(
            PORT,
            &secret,
            "GET",
            &target,
            None,
            &[],
            Duration::from_secs(10),
        )?;
        if !(200..300).contains(&response.status) {
            return Err(format!("HTTP {}", response.status));
        }
        serde_json::from_slice(&response.body)
            .map_err(|error| format!("Resposta inválida do Spring: {error}"))
    })
    .await
    .map_err(|error| error.to_string())?
}

#[tauri::command]
async fn library_list(app: tauri::AppHandle) -> Result<Value, String> {
    tauri::async_runtime::spawn_blocking(move || {
        let backend = app.state::<Backend>();
        let secret = ensure_spring(&app, &backend)?;
        let response = auth_http::send_request(
            PORT,
            &secret,
            "GET",
            "/api/v1/analytics/library",
            None,
            &[],
            Duration::from_secs(30),
        )?;
        if !(200..300).contains(&response.status) {
            return Err(format!("HTTP {}", response.status));
        }
        serde_json::from_slice(&response.body)
            .map_err(|error| format!("Resposta inválida da biblioteca: {error}"))
    })
    .await
    .map_err(|error| error.to_string())?
}

#[tauri::command]
async fn library_calibration(
    app: tauri::AppHandle,
    id: String,
) -> Result<calibration::LibraryResponse, String> {
    if validate_library_id(&id).is_err() {
        return Ok(calibration::LibraryResponse::Disabled {
            reason: "unknownMatch",
        });
    }
    let entries = library_list(app.clone()).await?;
    let Some(entry) = entries
        .as_array()
        .and_then(|entries| entries.iter().find(|entry| entry["id"] == id))
        .cloned()
    else {
        return Ok(calibration::LibraryResponse::Disabled {
            reason: "unknownMatch",
        });
    };
    tauri::async_runtime::spawn_blocking(move || calibration::library_response(&app, &id, &entry))
        .await
        .map_err(|error| error.to_string())
}

#[tauri::command]
async fn library_edit(
    app: tauri::AppHandle,
    id: String,
    mut metadata: Value,
) -> Result<Value, String> {
    validate_library_id(&id)?;
    inbox::normalize_metadata_colors(&mut metadata)?;
    tauri::async_runtime::spawn_blocking(move || {
        let backend = app.state::<Backend>();
        let secret = ensure_spring(&app, &backend)?;
        let body = serde_json::to_vec(&metadata).map_err(|e| e.to_string())?;
        let target = format!("/api/v1/analytics/library/{}", percent_encode(&id));
        let response = auth_http::send_request(
            PORT,
            &secret,
            "PUT",
            &target,
            Some("application/json"),
            &body,
            Duration::from_secs(30),
        )?;
        if !(200..300).contains(&response.status) {
            return Err(format!("HTTP {}", response.status));
        }
        serde_json::from_slice(&response.body)
            .map_err(|error| format!("Resposta inválida da biblioteca: {error}"))
    })
    .await
    .map_err(|error| error.to_string())?
}

#[tauri::command]
async fn library_delete(app: tauri::AppHandle, id: String) -> Result<(), String> {
    validate_library_id(&id)?;
    tauri::async_runtime::spawn_blocking(move || {
        let backend = app.state::<Backend>();
        let secret = ensure_spring(&app, &backend)?;
        let target = format!("/api/v1/analytics/library/{}", percent_encode(&id));
        let response = auth_http::send_request(
            PORT,
            &secret,
            "DELETE",
            &target,
            None,
            &[],
            Duration::from_secs(30),
        )?;
        if !(200..300).contains(&response.status) {
            return Err(format!("HTTP {}", response.status));
        }
        Ok(())
    })
    .await
    .map_err(|error| error.to_string())?
}

#[tauri::command]
async fn library_open(app: tauri::AppHandle, id: String) -> Result<Value, String> {
    validate_library_id(&id)?;
    tauri::async_runtime::spawn_blocking(move || {
        let backend = app.state::<Backend>();
        let secret = ensure_spring(&app, &backend)?;
        let target = format!("/api/v1/analytics/library/{}/open", percent_encode(&id));
        let response = auth_http::send_request(
            PORT,
            &secret,
            "POST",
            &target,
            None,
            &[],
            Duration::from_secs(300),
        )?;
        if !(200..300).contains(&response.status) {
            return Err(format!("HTTP {}", response.status));
        }
        serde_json::from_slice(&response.body)
            .map_err(|error| format!("Resposta inválida ao abrir partida: {error}"))
    })
    .await
    .map_err(|error| error.to_string())?
}

#[tauri::command]
async fn upload_begin(
    app: tauri::AppHandle,
    file_name: String,
    mut metadata: Value,
) -> Result<String, String> {
    inbox::normalize_metadata_colors(&mut metadata)?;
    tauri::async_runtime::spawn_blocking(move || {
        let uploads = app.state::<PendingUploads>();
        uploads.expire_abandoned();
        let upload_id = auth_http::encode_hex(&auth_http::random_bytes_32()?[..16]);
        let mut items = uploads.items.lock().map_err(|e| e.to_string())?;
        if items.len() >= MAX_PENDING_UPLOADS {
            return Err("Limite de envios simultâneos atingido".into());
        }
        let file = tempfile::Builder::new()
            .prefix(UPLOAD_TEMP_PREFIX)
            .tempfile()
            .map_err(|e| format!("Falha ao preparar arquivo temporário: {e}"))?;
        let cancelled = Arc::new(AtomicBool::new(false));
        uploads
            .cancel_flags
            .lock()
            .map_err(|e| e.to_string())?
            .insert(upload_id.clone(), Arc::clone(&cancelled));
        items.insert(
            upload_id.clone(),
            PendingUpload {
                file,
                file_name,
                metadata,
                written: 0,
                cancelled,
                last_activity: Instant::now(),
            },
        );
        Ok(upload_id)
    })
    .await
    .map_err(|error| error.to_string())?
}

#[tauri::command]
async fn upload_chunk(
    app: tauri::AppHandle,
    request: tauri::ipc::Request<'_>,
) -> Result<(), String> {
    let upload_id = request
        .headers()
        .get("x-upload-id")
        .and_then(|v| v.to_str().ok())
        .ok_or("Identificador de envio ausente")?
        .to_owned();
    let bytes = match request.body() {
        InvokeBody::Raw(data) => data.clone(),
        InvokeBody::Json(_) => return Err("Corpo binário esperado".into()),
    };
    tauri::async_runtime::spawn_blocking(move || {
        let uploads = app.state::<PendingUploads>();
        let mut items = uploads.items.lock().map_err(|e| e.to_string())?;
        let upload = items
            .get_mut(&upload_id)
            .ok_or("Envio não encontrado ou cancelado")?;
        if upload.cancelled.load(Ordering::Relaxed) {
            return Err("CANCELLED".into());
        }
        let next_size = upload
            .written
            .checked_add(bytes.len() as u64)
            .ok_or("Tamanho do arquivo excede o limite")?;
        if next_size > MAX_UPLOAD_BYTES {
            return Err("HTTP 413".into());
        }
        upload
            .file
            .as_file_mut()
            .write_all(&bytes)
            .map_err(|e| format!("Falha ao gravar parte do arquivo: {e}"))?;
        upload.written = next_size;
        upload.last_activity = Instant::now();
        Ok(())
    })
    .await
    .map_err(|error| error.to_string())?
}

#[tauri::command]
async fn upload_finish(app: tauri::AppHandle, upload_id: String) -> Result<Value, String> {
    tauri::async_runtime::spawn_blocking(move || {
        let uploads = app.state::<PendingUploads>();
        let mut upload = uploads.take_for_sending(&upload_id)?;
        let result = (|| -> Result<Value, String> {
            if upload.cancelled.load(Ordering::Relaxed) {
                return Err("CANCELLED".into());
            }
            let backend = app.state::<Backend>();
            let secret = ensure_spring(&app, &backend)?;
            upload
                .file
                .as_file_mut()
                .flush()
                .and_then(|_| upload.file.as_file_mut().seek(SeekFrom::Start(0)))
                .map_err(|e| format!("Falha ao preparar arquivo para envio: {e}"))?;
            let metadata_json = upload.metadata.to_string();
            let file_name = if upload.file_name.trim().is_empty() {
                "tracking.json"
            } else {
                upload.file_name.as_str()
            };
            let mut parts = vec![
                auth_http::MultipartPart {
                    name: "file",
                    filename: Some(file_name),
                    content_type: Some("application/json"),
                    content: auth_http::MultipartContent::Stream {
                        reader: upload.file.as_file_mut(),
                        len: upload.written,
                    },
                },
                auth_http::MultipartPart {
                    name: "metadata",
                    filename: None,
                    content_type: Some("application/json"),
                    content: auth_http::MultipartContent::Bytes(metadata_json.as_bytes()),
                },
            ];
            let response = auth_http::send_multipart(
                PORT,
                &secret,
                "/api/v1/analytics/library",
                &mut parts,
                Duration::from_secs(300),
                Some(&upload.cancelled),
            )?;
            let body: Value = serde_json::from_slice(&response.body).unwrap_or(Value::Null);
            Ok(json!({ "status": response.status, "body": body }))
        })();
        uploads.finish_sending(&upload_id);
        result
    })
    .await
    .map_err(|error| error.to_string())?
}

#[tauri::command]
fn upload_cancel(
    uploads: tauri::State<'_, PendingUploads>,
    upload_id: String,
) -> Result<(), String> {
    uploads.cancel(&upload_id)
}

fn main() {
    cleanup_orphan_uploads();
    tauri::Builder::default()
        .plugin(tauri_plugin_dialog::init())
        .manage(video::VideoLock::default())
        .manage(inbox::VideoSearch::default())
        .register_asynchronous_uri_scheme_protocol("match-video", |context, request, responder| {
            let app = context.app_handle().clone();
            tauri::async_runtime::spawn_blocking(move || {
                responder.respond(video::serve(&app, request));
            });
        })
        .manage(Backend {
            spring: Mutex::new(None),
        })
        .manage(PendingUploads::default())
        .invoke_handler(tauri::generate_handler![
            analytics,
            library_list,
            library_calibration,
            library_edit,
            library_delete,
            library_open,
            upload_begin,
            upload_chunk,
            upload_finish,
            upload_cancel,
            inbox::inbox_choose,
            inbox::inbox_choose_videos,
            inbox::inbox_search_videos,
            inbox::inbox_cancel_video_search,
            inbox::inbox_list,
            inbox::inbox_import,
            video::video_info,
            video::choose_video,
            video::remove_video,
            video::video_offset,
            video::forget_videos,
            video::video_fullscreen
        ])
        .run(tauri::generate_context!())
        .expect("run TaticAnalytics");
}

#[cfg(test)]
mod tests {
    use super::*;

    fn make_row(addr: [u8; 4], port: u16, state: i32, pid: u32) -> MIB_TCPROW_OWNER_PID {
        MIB_TCPROW_OWNER_PID {
            dwState: state as u32,
            dwLocalAddr: u32::from_ne_bytes(addr),
            dwLocalPort: u32::from(port.to_be()),
            dwRemoteAddr: 0,
            dwRemotePort: 0,
            dwOwningPid: pid,
        }
    }

    fn encode_table(count_override: Option<u32>, rows: &[MIB_TCPROW_OWNER_PID]) -> Vec<u8> {
        let table_offset = offset_of!(MIB_TCPTABLE_OWNER_PID, table);
        let row_size = size_of::<MIB_TCPROW_OWNER_PID>();
        let mut buf = vec![0u8; table_offset + rows.len() * row_size];
        let count = count_override.unwrap_or(rows.len() as u32);
        buf[..4].copy_from_slice(&count.to_ne_bytes());
        for (i, row) in rows.iter().enumerate() {
            let start = table_offset + i * row_size;
            let bytes = unsafe {
                std::slice::from_raw_parts(
                    (row as *const MIB_TCPROW_OWNER_PID).cast::<u8>(),
                    row_size,
                )
            };
            buf[start..start + row_size].copy_from_slice(bytes);
        }
        buf
    }

    #[test]
    fn tcp_table_empty_table_is_rejected() {
        let buf = encode_table(Some(0), &[]);
        assert!(parse_tcp_listener_owner(&buf, 4242).is_err());
    }

    #[test]
    fn tcp_table_single_matching_row_is_accepted() {
        let row = make_row([127, 0, 0, 1], PORT, MIB_TCP_STATE_LISTEN, 4242);
        let buf = encode_table(None, &[row]);
        assert!(parse_tcp_listener_owner(&buf, 4242).is_ok());
    }

    #[test]
    fn tcp_table_conflicting_listener_is_rejected() {
        let mine = make_row([127, 0, 0, 1], PORT, MIB_TCP_STATE_LISTEN, 4242);
        let other = make_row([0, 0, 0, 0], PORT, MIB_TCP_STATE_LISTEN, 9999);
        let buf = encode_table(None, &[mine, other]);
        assert!(parse_tcp_listener_owner(&buf, 4242).is_err());
    }

    #[test]
    fn tcp_table_count_larger_than_buffer_is_rejected() {
        let row = make_row([127, 0, 0, 1], PORT, MIB_TCP_STATE_LISTEN, 4242);
        let buf = encode_table(Some(5), &[row]);
        assert!(parse_tcp_listener_owner(&buf, 4242).is_err());
    }

    #[test]
    fn tcp_table_misaligned_start_is_parsed_safely() {
        let row = make_row([127, 0, 0, 1], PORT, MIB_TCP_STATE_LISTEN, 4242);
        let encoded = encode_table(None, &[row]);
        let mut misaligned = vec![0xAAu8];
        misaligned.extend_from_slice(&encoded);
        assert!(parse_tcp_listener_owner(&misaligned[1..], 4242).is_ok());
    }

    #[test]
    #[cfg(not(dev))]
    fn release_build_disables_dev_cfg() {
        assert!(!cfg!(dev));
    }

    #[test]
    fn analytics_frames_view_accepts_only_a_bounded_numeric_window() {
        assert_eq!(
            analytics_path("frames", None, Some(1), Some(300)),
            Ok(("frames".into(), Some("from=1&to=300".into())))
        );
        for (from, to) in [
            (Some(0), Some(1)),
            (Some(2), Some(1)),
            (Some(1), Some(301)),
            (Some(1), None),
            (None, Some(1)),
            (None, None),
            (Some(u32::MAX), Some(u32::MAX)),
        ] {
            assert!(analytics_path("frames", None, from, to).is_err());
        }
        assert!(analytics_path("frames", Some(1), Some(1), Some(2)).is_err());
        assert!(analytics_path("players", None, Some(1), Some(2)).is_err());
        assert!(analytics_path("../library", None, None, None).is_err());
        assert_eq!(
            analytics_path("stats", Some(7), None, None),
            Ok(("player/7/stats".into(), None))
        );
    }

    #[test]
    fn library_id_validation_rejects_traversal_and_invalid_chars() {
        assert!(validate_library_id("match_123-abc").is_ok());
        assert!(validate_library_id("").is_err());
        assert!(validate_library_id(".").is_err());
        assert!(validate_library_id("..").is_err());
        assert!(validate_library_id("../secret").is_err());
        assert!(validate_library_id("a/b").is_err());
        assert!(validate_library_id(&"a".repeat(65)).is_err());
    }

    #[test]
    fn upload_cancel_reaches_in_flight_transmission() {
        let uploads = PendingUploads::default();
        let file = NamedTempFile::new().unwrap();
        let cancelled = Arc::new(AtomicBool::new(false));
        uploads
            .cancel_flags
            .lock()
            .unwrap()
            .insert("u1".into(), Arc::clone(&cancelled));
        uploads.items.lock().unwrap().insert(
            "u1".into(),
            PendingUpload {
                file,
                file_name: "m.json".into(),
                metadata: json!({}),
                written: 0,
                cancelled: Arc::clone(&cancelled),
                last_activity: Instant::now(),
            },
        );
        let in_flight = uploads.take_for_sending("u1").unwrap();
        assert!(!in_flight.cancelled.load(Ordering::Relaxed));
        uploads.cancel("u1").unwrap();
        assert!(in_flight.cancelled.load(Ordering::Relaxed));
        uploads.finish_sending("u1");
        assert!(uploads.cancel_flags.lock().unwrap().is_empty());

        // Cancelling before finish must also remove cancel_flags (no leak)
        let f2 = NamedTempFile::new().unwrap();
        let c2 = Arc::new(AtomicBool::new(false));
        uploads
            .cancel_flags
            .lock()
            .unwrap()
            .insert("u2".into(), Arc::clone(&c2));
        uploads.items.lock().unwrap().insert(
            "u2".into(),
            PendingUpload {
                file: f2,
                file_name: "m2.json".into(),
                metadata: json!({}),
                written: 0,
                cancelled: Arc::clone(&c2),
                last_activity: Instant::now(),
            },
        );
        uploads.cancel("u2").unwrap();
        assert!(c2.load(Ordering::Relaxed));
        assert!(uploads.cancel_flags.lock().unwrap().is_empty());
    }
}
