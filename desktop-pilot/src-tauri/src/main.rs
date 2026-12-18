#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use reqwest::blocking::Client;
mod inbox;
mod video;
use serde_json::Value;
use std::{
    io::{BufRead, BufReader},
    mem::{size_of, zeroed},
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
    System::JobObjects::{
        AssignProcessToJobObject, CreateJobObjectW, JobObjectExtendedLimitInformation,
        SetInformationJobObject, JOBOBJECT_EXTENDED_LIMIT_INFORMATION,
        JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE,
    },
    System::Threading::CREATE_NO_WINDOW,
};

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

fn resolve_java(app: &tauri::AppHandle) -> PathBuf {
    if let Ok(bundled) = app
        .path()
        .resolve("jre/bin/java.exe", BaseDirectory::Resource)
    {
        if bundled.is_file() {
            return bundled;
        }
    }
    std::env::var_os("JAVA_HOME")
        .map(|home| PathBuf::from(home).join("bin/java.exe"))
        .unwrap_or_else(|| PathBuf::from("java.exe"))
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
    let child = Command::new(java)
        .current_dir(jar.parent().expect("Spring resource directory"))
        .arg("-Dfile.encoding=UTF-8")
        .arg("-jar")
        .arg("spring.jar")
        .args([
            "--server.address=127.0.0.1",
            "--server.port=18780",
            "--spring.output.ansi.enabled=never",
            "--taticanalytics.cors.allowed-origins=http://tauri.localhost,http://127.0.0.1:14730",
        ])
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .creation_flags(CREATE_NO_WINDOW)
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
        let jar = app
            .path()
            .resolve("spring.jar", BaseDirectory::Resource)
            .map_err(|error| error.to_string())?;
        let java = resolve_java(app);
        *spring = Some(start_spring(&jar, &java)?);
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
