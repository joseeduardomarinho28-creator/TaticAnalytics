use crate::{
    auth_http::{self, MultipartContent, MultipartPart},
    ensure_spring, video, Backend, PORT,
};
use serde_json::{json, Value};
use sha2::{Digest, Sha256};
use std::{
    fs::{self, File},
    io::{self, Read, Seek, SeekFrom},
    os::windows::fs::{MetadataExt, OpenOptionsExt},
    path::{Component, Path, PathBuf},
    sync::{
        atomic::{AtomicBool, Ordering},
        Arc, Mutex,
    },
};
use tauri::{AppHandle, Manager};
use tauri_plugin_dialog::DialogExt;

const DESCRIPTOR_MAX: u64 = 64 * 1024;
pub(crate) const TRACKING_MAX: u64 = 640 * 1024 * 1024;

fn settings(app: &AppHandle) -> Result<PathBuf, String> {
    let base = std::env::var_os("TATICANALYTICS_LIBRARY_DIRECTORY")
        .map(PathBuf::from)
        .map(Ok)
        .unwrap_or_else(|| app.path().app_local_data_dir().map_err(|e| e.to_string()))?;
    Ok(base.join("inbox-folder.json"))
}

fn folder(app: &AppHandle) -> Result<PathBuf, String> {
    let file = settings(app)?;
    match File::open(file) {
        Ok(file) => serde_json::from_reader(file.take(DESCRIPTOR_MAX)).map_err(|e| e.to_string()),
        Err(e) if e.kind() == io::ErrorKind::NotFound => {
            if let Some(path) = std::env::var_os("TATIC_INBOX_DIR") {
                return Ok(path.into());
            }
            Ok(app
                .path()
                .home_dir()
                .map_err(|e| e.to_string())?
                .join(".taticanalytics/inbox"))
        }
        Err(e) => Err(e.to_string()),
    }
}

pub(crate) fn safe_path(path: &Path) -> io::Result<PathBuf> {
    video::require_local_drive(path)?;
    let ancestors = path.ancestors().collect::<Vec<_>>();
    for part in ancestors.into_iter().rev() {
        if part.file_name().is_some() && fs::symlink_metadata(part)?.file_attributes() & 0x400 != 0
        {
            return Err(io::Error::new(
                io::ErrorKind::PermissionDenied,
                "Reparse point",
            ));
        }
    }
    let canonical = path.canonicalize()?;
    video::require_local_drive(&canonical)?;
    Ok(canonical)
}

pub(crate) fn plain_file(path: &Path) -> io::Result<File> {
    if safe_path(path)? != path {
        return Err(io::Error::new(
            io::ErrorKind::PermissionDenied,
            "Path changed",
        ));
    }
    video::open_plain_file(path)
}

pub(crate) fn run_path(root: &Path, id: &str) -> Result<PathBuf, String> {
    if id.is_empty()
        || id.len() > 255
        || id.contains([':', '/', '\\'])
        || !matches!(
            Path::new(id).components().collect::<Vec<_>>().as_slice(),
            [Component::Normal(_)]
        )
    {
        return Err("Invalid run directory".into());
    }
    let run = safe_path(&root.join(id)).map_err(|e| e.to_string())?;
    if run.parent() != Some(root) || run.file_name().and_then(|v| v.to_str()) != Some(id) {
        return Err("Invalid run directory".into());
    }
    Ok(run)
}

fn hex_hash(value: &Value) -> bool {
    value.as_str().is_some_and(|s| {
        s.len() == 64
            && s.bytes()
                .all(|b| b.is_ascii_digit() || (b'a'..=b'f').contains(&b))
    })
}

const INVALID_TEAM_COLOR: &str = "Invalid team color";

fn normalize_css_color(input: &str) -> Result<String, String> {
    if input.len() > 64 || input.bytes().any(|b| (b < 0x20 && b != b'\t') || b >= 0x7f) {
        return Err(INVALID_TEAM_COLOR.into());
    }
    let trimmed = input.trim();
    if trimmed.is_empty() || trimmed.len() > 32 {
        return Err(INVALID_TEAM_COLOR.into());
    }
    if let Some(hex) = trimmed.strip_prefix('#') {
        if hex.len() == 3 && hex.bytes().all(|b| b.is_ascii_hexdigit()) {
            let b = hex.to_ascii_lowercase();
            let bytes = b.as_bytes();
            return Ok(format!(
                "#{}{}{}{}{}{}",
                bytes[0] as char,
                bytes[0] as char,
                bytes[1] as char,
                bytes[1] as char,
                bytes[2] as char,
                bytes[2] as char,
            ));
        }
        if hex.len() == 6 && hex.bytes().all(|b| b.is_ascii_hexdigit()) {
            return Ok(format!("#{}", hex.to_ascii_lowercase()));
        }
        return Err(INVALID_TEAM_COLOR.into());
    }
    if trimmed.len() >= 5 && trimmed[..4].eq_ignore_ascii_case("rgb(") && trimmed.ends_with(')') {
        let inner = trimmed[4..trimmed.len() - 1].trim();
        let parts: Vec<&str> = if inner.contains(',') {
            inner.split(',').map(str::trim).collect()
        } else {
            inner.split_ascii_whitespace().collect()
        };
        if parts.len() == 3
            && parts
                .iter()
                .all(|p| !p.is_empty() && p.len() <= 3 && p.bytes().all(|b| b.is_ascii_digit()))
        {
            if let (Ok(r), Ok(g), Ok(b)) = (
                parts[0].parse::<u8>(),
                parts[1].parse::<u8>(),
                parts[2].parse::<u8>(),
            ) {
                return Ok(format!("#{r:02x}{g:02x}{b:02x}"));
            }
        }
    }
    Err(INVALID_TEAM_COLOR.into())
}

pub fn normalize_metadata_colors(metadata: &mut Value) -> Result<(), String> {
    normalize_color_fields(metadata, ["homeTeamColor", "awayTeamColor"])
}

fn normalize_color_fields(metadata: &mut Value, fields: [&str; 2]) -> Result<(), String> {
    if let Some(obj) = metadata.as_object_mut() {
        for key in fields {
            if let Some(val) = obj.get_mut(key) {
                match val {
                    Value::Null => {}
                    Value::String(raw)
                        if raw.len() <= 64 && raw.bytes().all(|b| matches!(b, b' ' | b'\t')) =>
                    {
                        *val = Value::Null;
                    }
                    Value::String(raw) => {
                        *val = Value::String(normalize_css_color(raw)?);
                    }
                    _ => return Err(INVALID_TEAM_COLOR.into()),
                }
            }
        }
    }
    Ok(())
}

fn descriptor(run: &Path, id: &str) -> Result<Option<Value>, String> {
    let path = run.join("match.json");
    match fs::symlink_metadata(&path) {
        Err(e) if e.kind() == io::ErrorKind::NotFound => return Ok(None),
        Err(e) => return Err(e.to_string()),
        Ok(_) => {}
    }
    let file = plain_file(&path).map_err(|e| e.to_string())?;
    let mut bytes = Vec::new();
    file.take(DESCRIPTOR_MAX + 1)
        .read_to_end(&mut bytes)
        .map_err(|e| e.to_string())?;
    if bytes.len() as u64 > DESCRIPTOR_MAX {
        return Err("Descriptor too large".into());
    }
    let mut descriptor: Value = serde_json::from_slice(&bytes).map_err(|e| e.to_string())?;
    let source = &descriptor["source_video"];
    if descriptor["format_version"].as_u64() != Some(1)
        || descriptor["run_id"] != id
        || descriptor["tracking_file"] != "tracking.json"
        || !hex_hash(&descriptor["tracking_sha256"])
        || descriptor["created_at"].as_str().is_none()
        || source["path"].as_str().is_none()
        || source["file_name"].as_str().is_none()
        || ![
            "home_team",
            "away_team",
            "competition",
            "annotated_video_path",
        ]
        .iter()
        .all(|key| {
            descriptor
                .get(key)
                .is_some_and(|v| v.is_null() || v.is_string())
        })
        || !descriptor
            .get("home_team_id")
            .is_some_and(|v| v.is_null() || matches!(v.as_u64(), Some(1 | 2)))
    {
        return Err("Invalid inbox descriptor".into());
    }
    normalize_color_fields(&mut descriptor, ["home_team_color", "away_team_color"])?;
    Ok(Some(descriptor))
}

fn inspect(run: &Path, id: &str) -> Result<Option<(Value, File, u64)>, String> {
    let Some(descriptor) = descriptor(run, id)? else {
        return Ok(None);
    };
    let mut tracking = plain_file(&run.join("tracking.json")).map_err(|e| e.to_string())?;
    let mut digest = Sha256::new();
    let size = io::copy(&mut (&mut tracking).take(TRACKING_MAX + 1), &mut digest)
        .map_err(|e| e.to_string())?;
    if size == 0
        || size > TRACKING_MAX
        || descriptor["tracking_sha256"] != format!("{:x}", digest.finalize())
    {
        return Err("Invalid tracking checksum or size".into());
    }
    tracking.rewind().map_err(|e| e.to_string())?;
    Ok(Some((descriptor, tracking, size)))
}

fn media_path(run: &Path, raw: &str) -> Option<PathBuf> {
    let path = Path::new(raw);
    let absolute = path.is_absolute();
    let candidate = if absolute {
        // Reject device and verbatim prefixes and alternate streams in untrusted input.
        if !matches!(path.components().next(), Some(Component::Prefix(p)) if matches!(p.kind(), std::path::Prefix::Disk(_)))
            || path.components().skip(1).any(|part| match part {
                Component::RootDir => false,
                Component::Normal(name) => name.to_string_lossy().contains(':'),
                _ => true,
            })
        {
            return None;
        }
        path.to_owned()
    } else {
        if raw.contains([':', '\\'])
            || !path
                .components()
                .all(|part| matches!(part, Component::Normal(_)))
        {
            return None;
        }
        run.join(path)
    };
    video::media_type(&candidate)?;
    let checked = safe_path(&candidate).ok()?;
    if (!absolute && !checked.starts_with(run)) || !fs::metadata(&checked).ok()?.is_file() {
        return None;
    }
    Some(checked)
}

fn entry(run: &Path, id: &str) -> Value {
    match inspect(run, id) {
        Ok(None) => json!({ "id": id, "state": "pending" }),
        Err(error) if error == INVALID_TEAM_COLOR => {
            json!({ "id": id, "state": "invalid", "reason": "invalidTeamColor" })
        }
        Err(_) => json!({ "id": id, "state": "invalid" }),
        Ok(Some((doc, _, _))) => ready_entry(run, id, &doc),
    }
}

fn ready_entry(run: &Path, id: &str, doc: &Value) -> Value {
    let source = &doc["source_video"];
    let fingerprint = (source["fingerprint_algorithm"] == "head_tail_64k_v1"
        && hex_hash(&source["fingerprint_sha256"])
        && source["file_size_bytes"]
            .as_i64()
            .is_some_and(|size| size >= 0))
    .then(|| source["fingerprint_sha256"].clone());
    let original = source["path"]
        .as_str()
        .and_then(|path| media_path(run, path));
    let annotated = doc["annotated_video_path"]
        .as_str()
        .and_then(|path| media_path(run, path));
    json!({
        "id": id, "state": "ready", "hash": doc["tracking_sha256"], "createdAt": doc["created_at"],
        "metadata": { "homeTeam": doc["home_team"].as_str().unwrap_or(""), "awayTeam": doc["away_team"].as_str().unwrap_or(""),
            "competition": doc["competition"], "homeTeamId": doc["home_team_id"],
            "homeTeamColor": doc["home_team_color"], "awayTeamColor": doc["away_team_color"] },
        "sourceVideo": { "fileName": source["file_name"], "fileSizeBytes": source["file_size_bytes"].as_i64(),
            "fingerprintSha256": fingerprint },
        "originalInRun": original.as_ref().is_some_and(|path| path.starts_with(run)),
        "annotatedInRun": annotated.as_ref().is_some_and(|path| path.starts_with(run)),
        "original": original,
        "annotated": annotated,
    })
}

#[tauri::command]
pub async fn inbox_choose(app: AppHandle) -> Result<bool, String> {
    choose_folder(app, false).await
}

#[tauri::command]
pub async fn inbox_choose_videos(app: AppHandle) -> Result<bool, String> {
    choose_folder(app, true).await
}

async fn choose_folder(app: AppHandle, videos: bool) -> Result<bool, String> {
    tauri::async_runtime::spawn_blocking(move || {
        let Some(picked) = app.dialog().file().blocking_pick_folder() else {
            return Ok(false);
        };
        let picked = picked.into_path().map_err(|e| e.to_string())?;
        let canonical = safe_path(&picked).map_err(|e| e.to_string())?;
        let picked = if videos { canonical } else { picked };
        let file = if videos {
            videos_settings(&app)?
        } else {
            settings(&app)?
        };
        let parent = file.parent().ok_or("Missing settings directory")?;
        fs::create_dir_all(parent).map_err(|e| e.to_string())?;
        let mut temp = tempfile::NamedTempFile::new_in(parent).map_err(|e| e.to_string())?;
        serde_json::to_writer(temp.as_file_mut(), &picked).map_err(|e| e.to_string())?;
        temp.persist(file).map_err(|e| e.to_string())?;
        Ok(true)
    })
    .await
    .map_err(|e| e.to_string())?
}

const SAMPLE: usize = 64 * 1024;
const MAX_DEPTH: usize = 4;
const MAX_ENTRIES: usize = 10_000;
const MAX_MATCHES: usize = 20;

fn videos_settings(app: &AppHandle) -> Result<PathBuf, String> {
    Ok(settings(app)?.with_file_name("inbox-videos-folder.json"))
}

fn videos_folder(app: &AppHandle) -> Result<Option<PathBuf>, String> {
    match File::open(videos_settings(app)?) {
        Ok(file) => serde_json::from_reader(file.take(DESCRIPTOR_MAX)).map_err(|e| e.to_string()),
        Err(e) if e.kind() == io::ErrorKind::NotFound => Ok(None),
        Err(e) => Err(e.to_string()),
    }
}

fn sampled_digest(mut file: impl Read + Seek, size: u64) -> io::Result<String> {
    let mut buffer = vec![0; SAMPLE];
    let mut digest = Sha256::new();
    let head = size.min(SAMPLE as u64) as usize;
    file.read_exact(&mut buffer[..head])?;
    digest.update(&buffer[..head]);
    let tail = size.saturating_sub(head as u64).min(SAMPLE as u64) as usize;
    if tail > 0 {
        file.seek(SeekFrom::Start(size - tail as u64))?;
        file.read_exact(&mut buffer[..tail])?;
        digest.update(&buffer[..tail]);
    }
    Ok(format!("{:x}", digest.finalize()))
}

// Exclude write and delete sharing while walking the directory's children.
fn pin_directory(path: &Path) -> io::Result<File> {
    let handle = fs::OpenOptions::new()
        .read(true)
        .share_mode(0x1) // FILE_SHARE_READ
        .custom_flags(0x02000000 | 0x00200000) // BACKUP_SEMANTICS | OPEN_REPARSE_POINT
        .open(path)?;
    let metadata = handle.metadata()?;
    if !metadata.is_dir() || metadata.file_attributes() & 0x400 != 0 {
        return Err(io::Error::new(
            io::ErrorKind::PermissionDenied,
            "Unsafe directory",
        ));
    }
    Ok(handle)
}

fn pin_ancestors(path: &Path) -> io::Result<Vec<File>> {
    video::require_local_drive(path)?;
    let mut ancestors = path.ancestors().collect::<Vec<_>>();
    ancestors.reverse();
    ancestors.into_iter().map(pin_directory).collect()
}

fn open_matching_sample(path: &Path, size: u64, digest: &str) -> Option<File> {
    video::media_type(path)?;
    // Callers pin all ancestors. Open the leaf without traversing a reparse point.
    let mut file = fs::OpenOptions::new()
        .read(true)
        .share_mode(0x1)
        .custom_flags(0x00200000) // FILE_FLAG_OPEN_REPARSE_POINT
        .open(path)
        .ok()?;
    let metadata = file.metadata().ok()?;
    if !metadata.is_file() || metadata.file_attributes() & 0x400 != 0 || metadata.len() != size {
        return None;
    }
    (sampled_digest(&mut file, size).ok()? == digest).then_some(file)
}

struct Search<'a> {
    size: u64,
    digest: &'a str,
    cancel: &'a AtomicBool,
    remaining: usize,
    limited: bool,
    matches: Vec<Value>,
}

impl Search<'_> {
    fn walk(&mut self, directory: &Path, depth: usize, items: fs::ReadDir) {
        for item in items {
            if self.cancel.load(Ordering::Relaxed) {
                return;
            }
            if self.remaining == 0 || self.matches.len() == MAX_MATCHES {
                self.limited = true;
                return;
            }
            self.remaining -= 1;
            let Ok(item) = item else { continue };
            let Ok(kind) = item.file_type() else { continue };
            let path = directory.join(item.file_name());
            if kind.is_dir() {
                if depth == MAX_DEPTH {
                    self.limited = true;
                } else if let Ok(_handle) = pin_directory(&path) {
                    if let Ok(children) = fs::read_dir(&path) {
                        self.walk(&path, depth + 1, children);
                    }
                }
            } else if kind.is_file()
                && open_matching_sample(&path, self.size, self.digest).is_some()
            {
                if let (Some(name), Some(path)) = (item.file_name().to_str(), path.to_str()) {
                    self.matches.push(json!({ "name": name, "path": path }));
                }
            }
        }
    }
}

#[derive(Default)]
struct SearchState {
    active: Option<(String, Arc<AtomicBool>)>,
    cancelled: Option<String>,
}

#[derive(Default)]
pub struct VideoSearch(Mutex<SearchState>);

#[tauri::command]
pub fn inbox_cancel_video_search(app: AppHandle, request: String) {
    let state = app.state::<VideoSearch>();
    if let Ok(mut search) = state.0.lock() {
        if let Some((_, token)) = search.active.as_ref().filter(|(id, _)| id == &request) {
            token.store(true, Ordering::Relaxed);
        }
        search.cancelled = Some(request);
    };
}

#[tauri::command]
pub async fn inbox_search_videos(
    app: AppHandle,
    id: String,
    request: String,
) -> Result<Value, String> {
    let token = Arc::new(AtomicBool::new(false));
    {
        let state = app.state::<VideoSearch>();
        let mut search = state.0.lock().map_err(|e| e.to_string())?;
        if search.cancelled.as_ref() == Some(&request) {
            return Ok(json!(null));
        }
        if let Some((_, previous)) = search.active.replace((request.clone(), token.clone())) {
            previous.store(true, Ordering::Relaxed);
        }
    }
    let handle = app.clone();
    let result = tauri::async_runtime::spawn_blocking(move || {
        if token.load(Ordering::Relaxed) {
            return Ok(json!(null));
        }
        let Some(configured) = videos_folder(&app)? else {
            return Ok(json!(null));
        };
        let root = safe_path(&folder(&app)?).map_err(|e| e.to_string())?;
        let run = run_path(&root, &id)?;
        let doc = descriptor(&run, &id)?.ok_or("Export changed")?;
        let current = ready_entry(&run, &id, &doc);
        let source = &current["sourceVideo"];
        let (Some(size), Some(digest)) = (
            source["fileSizeBytes"].as_u64(),
            source["fingerprintSha256"].as_str(),
        ) else {
            return Err("Missing source fingerprint".into());
        };
        if !current["original"].is_null() {
            return Err("Original already available".into());
        }
        let _handles = pin_ancestors(&configured).map_err(|e| e.to_string())?;
        let directory = safe_path(&configured).map_err(|e| e.to_string())?;
        let items = fs::read_dir(&directory).map_err(|e| e.to_string())?;
        let mut search = Search {
            size,
            digest,
            cancel: &token,
            remaining: MAX_ENTRIES,
            limited: false,
            matches: vec![],
        };
        search.walk(&directory, 0, items);
        Ok(json!({ "matches": search.matches, "limited": search.limited }))
    })
    .await;
    let state = handle.state::<VideoSearch>();
    let mut search = state.0.lock().map_err(|e| e.to_string())?;
    if search.active.as_ref().is_some_and(|(id, _)| id == &request) {
        search.active = None;
    }
    result.map_err(|e| e.to_string())?
}

fn link_suggestion(app: &AppHandle, current: &Value, id: &str, path: &Path) -> Option<()> {
    if !current["original"].is_null() {
        return None;
    }
    let configured = videos_folder(app).ok()??;
    let relative = path.strip_prefix(&configured).ok()?;
    if relative.components().count() > MAX_DEPTH + 1
        || !relative.components().all(
            |part| matches!(part, Component::Normal(name) if !name.to_string_lossy().contains(':')),
        )
    {
        return None;
    }
    let _handles = pin_ancestors(path.parent()?).ok()?;
    let source = &current["sourceVideo"];
    let _file = open_matching_sample(
        path,
        source["fileSizeBytes"].as_u64()?,
        source["fingerprintSha256"].as_str()?,
    )?;
    video::link_confirmed(app, id, "original", path).ok()
}

#[tauri::command]
pub async fn inbox_list(app: AppHandle, verify: bool) -> Result<Value, String> {
    tauri::async_runtime::spawn_blocking(move || {
        let path = folder(&app)?;
        let Ok(root) = safe_path(&path) else {
            return Ok(json!({ "path": path, "connected": false, "runs": [] }));
        };
        let Ok(items) = fs::read_dir(&root) else {
            return Ok(json!({ "path": path, "connected": false, "runs": [] }));
        };
        let mut runs = Vec::new();
        for item in items {
            let item = item.map_err(|e| e.to_string())?;
            let kind = item.file_type().map_err(|e| e.to_string())?;
            if !kind.is_dir() && !kind.is_symlink() {
                continue;
            }
            let Ok(id) = item.file_name().into_string() else {
                continue;
            };
            runs.push(match run_path(&root, &id) {
                Ok(run) if verify => entry(&run, &id),
                Ok(_) => json!({ "id": id, "state": "detected" }),
                Err(_) => json!({ "id": id, "state": "invalid" }),
            });
        }
        runs.sort_by(|a, b| b["id"].as_str().cmp(&a["id"].as_str()));
        Ok(json!({ "path": path, "connected": true, "runs": runs }))
    })
    .await
    .map_err(|e| e.to_string())?
}

#[tauri::command]
pub async fn inbox_import(
    app: AppHandle,
    id: String,
    reviewed: Value,
    metadata: Value,
    replacement: Option<Value>,
    links: Value,
    suggestion: Option<String>,
) -> Result<Value, String> {
    let mut metadata = metadata;
    normalize_metadata_colors(&mut metadata)?;
    tauri::async_runtime::spawn_blocking(move || {
        let root = safe_path(&folder(&app)?).map_err(|e| e.to_string())?;
        let run = run_path(&root, &id)?;
        let Some((doc, mut tracking, size)) = inspect(&run, &id)? else {
            return Err("Export changed".into());
        };
        let current = ready_entry(&run, &id, &doc);
        if current != reviewed || current["state"] != "ready" {
            return Err("Export changed".into());
        }
        let calibration = crate::calibration::prepare(
            &run,
            &doc,
            &tracking,
            current["original"].as_str().map(Path::new),
        );
        tracking.rewind().map_err(|e| e.to_string())?;
        let confirmed_links = ["original", "annotated"]
            .into_iter()
            .filter_map(|variant| {
                current[variant]
                    .as_str()
                    .filter(|path| links[variant] == *path)
                    .map(|path| (variant, path))
            })
            .collect::<Vec<_>>();
        let metadata_json = metadata.to_string();
        let source_video_json = current["sourceVideo"].to_string();
        let tracking_hash = current["hash"].as_str().ok_or("Missing hash")?.to_owned();
        let replace_id = replacement
            .as_ref()
            .map(|r| r["id"].as_str().ok_or("Missing ID").map(str::to_owned))
            .transpose()?;
        let replace_hash = replacement
            .as_ref()
            .map(|r| {
                r["hash"]
                    .as_str()
                    .ok_or("Missing replacement hash")
                    .map(str::to_owned)
            })
            .transpose()?;
        let mut limited = tracking.take(size);
        let mut parts = vec![
            MultipartPart {
                name: "file",
                filename: Some("tracking.json"),
                content_type: Some("application/json"),
                content: MultipartContent::Stream {
                    reader: &mut limited,
                    len: size,
                },
            },
            MultipartPart {
                name: "metadata",
                filename: None,
                content_type: Some("application/json"),
                content: MultipartContent::Bytes(metadata_json.as_bytes()),
            },
            MultipartPart {
                name: "sourceVideo",
                filename: None,
                content_type: Some("application/json"),
                content: MultipartContent::Bytes(source_video_json.as_bytes()),
            },
            MultipartPart {
                name: "trackingSha256",
                filename: None,
                content_type: None,
                content: MultipartContent::Bytes(tracking_hash.as_bytes()),
            },
        ];
        if let (Some(rid), Some(rhash)) = (replace_id.as_deref(), replace_hash.as_deref()) {
            parts.push(MultipartPart {
                name: "replaceId",
                filename: None,
                content_type: None,
                content: MultipartContent::Bytes(rid.as_bytes()),
            });
            parts.push(MultipartPart {
                name: "replaceHash",
                filename: None,
                content_type: None,
                content: MultipartContent::Bytes(rhash.as_bytes()),
            });
        }
        let backend = app.state::<Backend>();
        let secret = ensure_spring(&app, &backend)?;
        let response = auth_http::send_multipart(
            PORT,
            &secret,
            "/api/v1/analytics/library",
            &mut parts,
            std::time::Duration::from_secs(300),
            None,
        )?;
        if !(200..300).contains(&response.status) {
            return Err(format!("HTTP {}", response.status));
        }
        let result: Value = serde_json::from_slice(&response.body).map_err(|e| e.to_string())?;
        let saved = result["entry"]["id"]
            .as_str()
            .ok_or("Missing saved entry")?;
        let mut link_failed = false;
        let replaced = result["replaced"] == true;
        if replaced {
            if let Some(old_hash) = replace_hash.as_deref().filter(|old| *old != tracking_hash) {
                crate::calibration::remove_revision(&app, saved, old_hash);
            }
        }
        if result["created"] == true || replaced {
            if let Some(path) = suggestion.as_deref() {
                link_failed = link_suggestion(&app, &current, saved, Path::new(path)).is_none();
            }
            for (variant, path) in confirmed_links {
                if video::link_confirmed(&app, saved, variant, Path::new(path)).is_err() {
                    link_failed = true;
                }
            }
        }
        let calibration_status = match calibration {
            Ok(data)
                if (result["created"] == true || replaced)
                    && result["entry"]["trackingSha256"] == tracking_hash =>
            {
                crate::calibration::save(&app, saved, &tracking_hash, &data)
            }
            Ok(_) => Err("existingMatch"),
            Err(reason) => Err(reason),
        };
        let calibration = match calibration_status {
            Ok(()) => json!({ "status": "available" }),
            Err(reason) => json!({ "status": "disabled", "reason": reason }),
        };
        Ok(json!({ "id": saved, "linkFailed": link_failed, "replaced": replaced, "calibration": calibration }))
    })
    .await
    .map_err(|e| e.to_string())?
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn sampled_digest_matches_the_v1_boundaries() {
        for size in [
            0,
            SAMPLE - 1,
            SAMPLE,
            2 * SAMPLE,
            2 * SAMPLE + 1,
            3 * SAMPLE,
        ] {
            let bytes: Vec<_> = (0..size).map(|index| (index % 251) as u8).collect();
            let expected = if size <= 2 * SAMPLE {
                Sha256::digest(&bytes)
            } else {
                let mut digest = Sha256::new();
                digest.update(&bytes[..SAMPLE]);
                digest.update(&bytes[size - SAMPLE..]);
                digest.finalize()
            };
            assert_eq!(
                sampled_digest(io::Cursor::new(bytes), size as u64).unwrap(),
                format!("{expected:x}")
            );
        }
    }

    #[test]
    fn search_finds_a_renamed_video_and_respects_limits_and_cancellation() {
        let temp = tempfile::tempdir().unwrap();
        let root = temp.path().canonicalize().unwrap();
        let bytes = vec![b'a'; 3 * SAMPLE];
        let digest = sampled_digest(io::Cursor::new(&bytes), bytes.len() as u64).unwrap();
        let nested = root.join("nested");
        fs::create_dir(&nested).unwrap();
        fs::write(nested.join("renamed.mp4"), &bytes).unwrap();
        fs::write(nested.join("same-size.mp4"), vec![b'b'; bytes.len()]).unwrap();
        fs::write(nested.join("same-bytes.txt"), &bytes).unwrap();
        fs::write(nested.join("wrong-size.mp4"), b"a").unwrap();
        let _handles = pin_ancestors(&root).unwrap();
        let cancel = AtomicBool::new(false);
        let mut search = Search {
            size: bytes.len() as u64,
            digest: &digest,
            cancel: &cancel,
            remaining: MAX_ENTRIES,
            limited: false,
            matches: vec![],
        };
        search.walk(&root, 0, fs::read_dir(&root).unwrap());
        assert_eq!(search.matches.len(), 1);
        assert_eq!(search.matches[0]["name"], "renamed.mp4");
        search.matches.clear();
        search.walk(&root, MAX_DEPTH, fs::read_dir(&root).unwrap());
        assert!(search.matches.is_empty() && search.limited);
        search.limited = false;
        search.remaining = 0;
        search.walk(&root, 0, fs::read_dir(&root).unwrap());
        assert!(search.matches.is_empty() && search.limited);
        search.limited = false;
        cancel.store(true, Ordering::Relaxed);
        search.walk(&root, 0, fs::read_dir(&root).unwrap());
        assert!(search.matches.is_empty() && !search.limited);
    }

    #[test]
    fn distinguishes_pending_verified_and_corrupt_exports() {
        let temp = tempfile::tempdir().unwrap();
        let run = temp.path().canonicalize().unwrap();
        let id = run.file_name().unwrap().to_str().unwrap();
        let tracking = b"{\"frames\":[]}";
        fs::write(run.join("tracking.json"), tracking).unwrap();
        assert_eq!(entry(&run, id)["state"], "pending");

        let mut doc = json!({
            "format_version": 1, "run_id": id, "created_at": "2026-12-17T15:30:00Z",
            "tracking_file": "tracking.json",
            "tracking_sha256": format!("{:x}", Sha256::digest(tracking)),
            "source_video": { "path": "/linux/video.mp4", "file_name": "video.mp4",
                "file_size_bytes": null, "fingerprint_sha256": null, "fingerprint_algorithm": null },
            "home_team": "Home", "away_team": "Away", "home_team_id": 1,
            "competition": null, "annotated_video_path": null
        });
        let descriptor = run.join("match.json");
        fs::write(&descriptor, doc.to_string()).unwrap();
        let verified = entry(&run, id);
        assert_eq!(verified["state"], "ready");
        assert_eq!(verified["metadata"]["homeTeam"], "Home");
        assert!(verified["original"].is_null());

        doc["calibration_file"] = json!("calibration.json");
        fs::write(run.join("calibration.json"), b"invalid").unwrap();
        fs::write(&descriptor, doc.to_string()).unwrap();
        let (inspected, tracking_file, _) = inspect(&run, id).unwrap().unwrap();
        assert_eq!(
            crate::calibration::prepare(&run, &inspected, &tracking_file, None).err(),
            Some("invalidCalibration")
        );
        assert_eq!(entry(&run, id), verified);

        fs::write(run.join("tracking.json"), b"modified").unwrap();
        assert_eq!(entry(&run, id)["state"], "invalid");
        fs::write(run.join("tracking.json"), tracking).unwrap();
        doc["tracking_file"] = json!("../tracking.json");
        fs::write(&descriptor, doc.to_string()).unwrap();
        assert_eq!(entry(&run, id)["state"], "invalid");
        doc["tracking_file"] = json!("tracking.json");
        doc["format_version"] = json!(2);
        fs::write(&descriptor, doc.to_string()).unwrap();
        assert_eq!(entry(&run, id)["state"], "invalid");
    }

    #[test]
    fn rejects_untrusted_video_paths() {
        let temp = tempfile::tempdir().unwrap();
        let dir = temp.path().canonicalize().unwrap();
        fs::write(dir.join("source.mp4"), b"test").unwrap();
        assert_eq!(media_path(&dir, "source.mp4"), Some(dir.join("source.mp4")));
        for path in [
            "/linux/source.mp4",
            r"\\server\source.mp4",
            "../source.mp4",
            "source.mp4:alternate",
            "tracking.json",
            r"C:source.mp4",
        ] {
            assert!(media_path(&dir, path).is_none(), "{path}");
        }
    }

    #[test]
    fn normalizes_and_rejects_untrusted_css_colors() {
        assert_eq!(normalize_css_color("#AbC").unwrap(), "#aabbcc");
        assert_eq!(normalize_css_color(" #0F1e2D ").unwrap(), "#0f1e2d");
        assert_eq!(normalize_css_color("rgb(10, 20, 30)").unwrap(), "#0a141e");
        assert_eq!(
            normalize_css_color("RGB( 255   0   128 )").unwrap(),
            "#ff0080"
        );

        let long_color = format!("#ffffff{}", "0".repeat(40));
        for bad in [
            "",
            "   ",
            "red",
            "#12345",
            "#gggggg",
            "rgb(256, 0, 0)",
            "rgb(-1, 0, 0)",
            "rgba(10, 20, 30, 0.5)",
            "red; background:url(x)",
            "javascript:alert(1)",
            "#fff\0",
            "#ff00ff\u{202e}",
            &long_color,
        ] {
            assert!(normalize_css_color(bad).is_err(), "Should reject {bad:?}");
        }

        let mut meta = json!({
            "homeTeam": "A",
            "awayTeam": "B",
            "homeTeamColor": "#F0a",
            "awayTeamColor": null
        });
        normalize_metadata_colors(&mut meta).unwrap();
        assert_eq!(meta["homeTeamColor"], "#ff00aa");
        assert!(meta["awayTeamColor"].is_null());

        let mut bad_meta = json!({ "homeTeamColor": 123 });
        assert!(normalize_metadata_colors(&mut bad_meta).is_err());
    }

    #[test]
    fn passes_through_valid_inbox_colors_and_rejects_invalid_ones() {
        let temp = tempfile::tempdir().unwrap();
        let run = temp.path().canonicalize().unwrap();
        let id = run.file_name().unwrap().to_str().unwrap();
        let tracking = b"{\"frames\":[]}";
        fs::write(run.join("tracking.json"), tracking).unwrap();
        let mut doc = json!({
            "format_version": 1, "run_id": id, "created_at": "2026-12-17T15:30:00Z",
            "tracking_file": "tracking.json",
            "tracking_sha256": format!("{:x}", Sha256::digest(tracking)),
            "source_video": { "path": "/linux/video.mp4", "file_name": "video.mp4",
                "file_size_bytes": null, "fingerprint_sha256": null, "fingerprint_algorithm": null },
            "home_team": "Home", "away_team": "Away", "home_team_id": 1,
            "home_team_color": "#C8102E", "away_team_color": "rgb(0, 70, 173)",
            "competition": null, "annotated_video_path": null
        });
        let descriptor = run.join("match.json");
        fs::write(&descriptor, doc.to_string()).unwrap();
        let verified = entry(&run, id);
        assert_eq!(verified["state"], "ready");
        assert_eq!(verified["metadata"]["homeTeamColor"], "#c8102e");
        assert_eq!(verified["metadata"]["awayTeamColor"], "#0046ad");

        for blank in [Value::Null, json!(""), json!(" \t ")] {
            doc["home_team_color"] = blank;
            fs::write(&descriptor, doc.to_string()).unwrap();
            let verified = entry(&run, id);
            assert_eq!(verified["state"], "ready");
            assert!(verified["metadata"]["homeTeamColor"].is_null());
        }
        doc["home_team_color"] = json!(123);
        fs::write(&descriptor, doc.to_string()).unwrap();
        assert_eq!(entry(&run, id)["reason"], "invalidTeamColor");

        doc["home_team_color"] = json!("red; background:url(x)");
        fs::write(&descriptor, doc.to_string()).unwrap();
        let invalid = entry(&run, id);
        assert_eq!(invalid["state"], "invalid");
        assert_eq!(invalid["reason"], "invalidTeamColor");
    }
}
