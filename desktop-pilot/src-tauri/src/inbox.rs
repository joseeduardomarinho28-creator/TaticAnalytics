use crate::{ensure_spring, video, Backend, API};
use reqwest::blocking::multipart::{Form, Part};
use serde_json::{json, Value};
use sha2::{Digest, Sha256};
use std::{
    fs::{self, File},
    io::{self, Read, Seek},
    os::windows::fs::MetadataExt,
    path::{Component, Path, PathBuf},
};
use tauri::{AppHandle, Manager};
use tauri_plugin_dialog::DialogExt;

const DESCRIPTOR_MAX: u64 = 64 * 1024;
const TRACKING_MAX: u64 = 640 * 1024 * 1024;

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

fn safe_path(path: &Path) -> io::Result<PathBuf> {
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

fn plain_file(path: &Path) -> io::Result<File> {
    if safe_path(path)? != path {
        return Err(io::Error::new(
            io::ErrorKind::PermissionDenied,
            "Path changed",
        ));
    }
    video::open_video(path)
}

fn run_path(root: &Path, id: &str) -> Result<PathBuf, String> {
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

fn inspect(run: &Path, id: &str) -> Result<Option<(Value, File, u64)>, String> {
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
    let descriptor: Value = serde_json::from_slice(&bytes).map_err(|e| e.to_string())?;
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
    json!({
        "id": id, "state": "ready", "hash": doc["tracking_sha256"], "createdAt": doc["created_at"],
        "metadata": { "homeTeam": doc["home_team"].as_str().unwrap_or(""), "awayTeam": doc["away_team"].as_str().unwrap_or(""),
            "competition": doc["competition"], "homeTeamId": doc["home_team_id"] },
        "sourceVideo": { "fileName": source["file_name"], "fileSizeBytes": source["file_size_bytes"].as_i64(),
            "fingerprintSha256": fingerprint },
        "original": source["path"].as_str().and_then(|path| media_path(run, path)),
        "annotated": doc["annotated_video_path"].as_str().and_then(|path| media_path(run, path)),
    })
}

#[tauri::command]
pub async fn inbox_choose(app: AppHandle) -> Result<bool, String> {
    tauri::async_runtime::spawn_blocking(move || {
        let Some(picked) = app.dialog().file().blocking_pick_folder() else {
            return Ok(false);
        };
        let picked = picked.into_path().map_err(|e| e.to_string())?;
        safe_path(&picked).map_err(|e| e.to_string())?;
        let file = settings(&app)?;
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
) -> Result<Value, String> {
    tauri::async_runtime::spawn_blocking(move || {
        let root = safe_path(&folder(&app)?).map_err(|e| e.to_string())?;
        let run = run_path(&root, &id)?;
        let Some((doc, tracking, size)) = inspect(&run, &id)? else {
            return Err("Export changed".into());
        };
        let current = ready_entry(&run, &id, &doc);
        if current != reviewed || current["state"] != "ready" {
            return Err("Export changed".into());
        }
        let confirmed_links = ["original", "annotated"]
            .into_iter()
            .filter_map(|variant| {
                current[variant]
                    .as_str()
                    .filter(|path| links[variant] == *path)
                    .map(|path| (variant, path))
            })
            .collect::<Vec<_>>();
        let json_part = |value: &Value| {
            Part::text(value.to_string())
                .mime_str("application/json")
                .map_err(|e| e.to_string())
        };
        let mut form = Form::new()
            .part(
                "file",
                Part::reader_with_length(tracking.take(size), size).file_name("tracking.json"),
            )
            .part("metadata", json_part(&metadata)?)
            .part("sourceVideo", json_part(&current["sourceVideo"])?)
            .text(
                "trackingSha256",
                current["hash"].as_str().ok_or("Missing hash")?.to_owned(),
            );
        if let Some(replacement) = &replacement {
            form = form
                .text(
                    "replaceId",
                    replacement["id"].as_str().ok_or("Missing ID")?.to_owned(),
                )
                .text(
                    "replaceHash",
                    replacement["hash"]
                        .as_str()
                        .ok_or("Missing replacement hash")?
                        .to_owned(),
                );
        }
        let backend = app.state::<Backend>();
        ensure_spring(&app, &backend)?;
        let result: Value = backend
            .client
            .post(format!("{API}/library"))
            .timeout(std::time::Duration::from_secs(300))
            .multipart(form)
            .send()
            .and_then(reqwest::blocking::Response::error_for_status)
            .and_then(reqwest::blocking::Response::json)
            .map_err(|e| e.to_string())?;
        let saved = result["entry"]["id"]
            .as_str()
            .ok_or("Missing saved entry")?;
        let mut link_failed = false;
        let replaced = result["replaced"] == true;
        if result["created"] == true || replaced {
            for (variant, path) in confirmed_links {
                if video::link_confirmed(&app, saved, variant, Path::new(path)).is_err() {
                    link_failed = true;
                }
            }
        }
        Ok(json!({ "id": saved, "linkFailed": link_failed, "replaced": replaced }))
    })
    .await
    .map_err(|e| e.to_string())?
}

#[cfg(test)]
mod tests {
    use super::*;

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
}
