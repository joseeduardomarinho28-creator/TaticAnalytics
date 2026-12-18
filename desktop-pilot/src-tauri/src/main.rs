#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use reqwest::blocking::Client;
mod inbox;
mod video;
use serde_json::Value;
use std::{
    io::{BufRead, BufReader},
    mem::{offset_of, size_of, zeroed},
    net::TcpListener,
    os::windows::{
        io::{AsRawHandle, FromRawHandle, OwnedHandle},
        process::CommandExt,
    },
    path::{Path, PathBuf},
    process::{Child, Command, Stdio},
    sync::{mpsc, Mutex},
    time::Duration,
};
use tauri::{path::BaseDirectory, Manager};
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
const API: &str = "http://127.0.0.1:18780/api/v1/analytics";

struct Spring {
    child: Child,
    _job: OwnedHandle,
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
            "Porta {PORT} ocupada por outro processo (PID {pid})"
        ));
    }
    if expected_found {
        Ok(())
    } else {
        Err(format!(
            "Serviço Spring (PID {expected_pid}) não está escutando em {ADDRESS}"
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
    let mut cmd = Command::new(java);
    cmd.current_dir(jar.parent().expect("Spring resource directory"))
        .arg("-Dfile.encoding=UTF-8")
        .arg("-jar")
        .arg(jar)
        .args([
            "--server.address=127.0.0.1",
            "--server.port=18780",
            "--spring.output.ansi.enabled=never",
            "--taticanalytics.cors.allowed-origins=http://tauri.localhost,http://127.0.0.1:14730",
        ])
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
    let mut spring = Spring { child, _job: job };
    if unsafe {
        AssignProcessToJobObject(spring._job.as_raw_handle(), spring.child.as_raw_handle())
    } == 0
    {
        return Err(format!(
            "Falha ao vincular Java à janela: {}",
            std::io::Error::last_os_error()
        ));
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
    client: Client,
}

fn ensure_spring(app: &tauri::AppHandle, backend: &Backend) -> Result<(), String> {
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
    if let Some(process) = spring.as_ref() {
        verify_listener_owner(process.child.id())?;
    }
    Ok(())
}

#[tauri::command]
async fn prepare_upload(app: tauri::AppHandle) -> Result<(), String> {
    tauri::async_runtime::spawn_blocking(move || ensure_spring(&app, &app.state::<Backend>()))
        .await
        .map_err(|error| error.to_string())?
}

#[tauri::command]
async fn analytics(
    app: tauri::AppHandle,
    player: Option<i32>,
    match_id: Option<String>,
    radius: Option<f64>,
    view: String,
) -> Result<Value, String> {
    let path = match (view.as_str(), player) {
        ("players" | "ball-in-play", None) => view,
        ("possession/teams" | "possession/players", None) => view,
        ("stats" | "heatmap", Some(id)) => format!("player/{id}/{view}"),
        _ => return Err("Consulta inválida".into()),
    };
    tauri::async_runtime::spawn_blocking(move || {
        let backend = app.state::<Backend>();
        ensure_spring(&app, &backend)?;
        let mut request = backend.client.get(format!("{API}/{path}"));
        if let Some(id) = match_id {
            request = request.query(&[("matchId", id)]);
        }
        if let Some(radius) = radius {
            request = request.query(&[("radius", radius)]);
        }
        request
            .send()
            .and_then(reqwest::blocking::Response::error_for_status)
            .and_then(reqwest::blocking::Response::json)
            .map_err(|error| format!("Falha ao consultar Spring: {error}"))
    })
    .await
    .map_err(|error| error.to_string())?
}

fn main() {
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
            client: Client::builder()
                .no_proxy()
                .timeout(Duration::from_secs(5))
                .build()
                .expect("create loopback client"),
        })
        .invoke_handler(tauri::generate_handler![
            analytics,
            inbox::inbox_choose,
            inbox::inbox_choose_videos,
            inbox::inbox_search_videos,
            inbox::inbox_cancel_video_search,
            inbox::inbox_list,
            inbox::inbox_import,
            prepare_upload,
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
}
