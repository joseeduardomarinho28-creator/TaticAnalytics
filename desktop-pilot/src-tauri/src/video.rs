use http_range::HttpRange;
use serde_json::{json, Value};
use std::{
    fs::{self, File},
    io::{Read, Seek, SeekFrom},
    os::windows::{
        ffi::OsStringExt,
        fs::{MetadataExt, OpenOptionsExt},
        io::AsRawHandle,
    },
    path::{Component, Path, PathBuf, Prefix},
    sync::Mutex,
};
use tauri::{
    http::{Method, Request, Response},
    AppHandle, Manager,
};
use tauri_plugin_dialog::DialogExt;
use windows_sys::Win32::{
    Storage::FileSystem::{
        GetDriveTypeW, GetFinalPathNameByHandleW, FILE_ATTRIBUTE_REPARSE_POINT,
        FILE_FLAG_OPEN_REPARSE_POINT,
    },
    System::WindowsProgramming::{DRIVE_CDROM, DRIVE_FIXED, DRIVE_RAMDISK, DRIVE_REMOVABLE},
};

#[derive(Default)]
pub struct VideoLock(Mutex<()>);

const VARIANTS: [&str; 2] = ["original", "annotated"];
const CHUNK: u64 = 1024 * 1024;

fn record_path(app: &AppHandle, id: &str) -> Result<PathBuf, String> {
    if id.len() != 36
        || !id.bytes().enumerate().all(|(i, b)| {
            if matches!(i, 8 | 13 | 18 | 23) {
                b == b'-'
            } else {
                b.is_ascii_hexdigit()
            }
        })
    {
        return Err("Invalid match ID".into());
    }
    let root = match std::env::var_os("TATICANALYTICS_LIBRARY_DIRECTORY") {
        Some(root) => PathBuf::from(root),
        None => app.path().app_local_data_dir().map_err(|e| e.to_string())?,
    };
    Ok(root.join("video-links").join(format!("{id}.json")))
}

fn read_record(path: &Path) -> Result<Value, String> {
    match File::open(path) {
        Ok(file) => serde_json::from_reader(file.take(128 * 1024)).map_err(|e| e.to_string()),
        Err(e) if e.kind() == std::io::ErrorKind::NotFound => Ok(json!({})),
        Err(e) => Err(e.to_string()),
    }
}

fn update(app: &AppHandle, id: &str, key: &str, value: Value) -> Result<(), String> {
    let lock = app.state::<VideoLock>();
    let _guard = lock.0.lock().map_err(|e| e.to_string())?;
    let path = record_path(app, id)?;
    let mut record = read_record(&path)?;
    record[key] = value;
    let directory = path.parent().ok_or("Invalid video directory")?;
    fs::create_dir_all(directory).map_err(|e| e.to_string())?;
    let mut temp = tempfile::NamedTempFile::new_in(directory).map_err(|e| e.to_string())?;
    serde_json::to_writer(temp.as_file_mut(), &record).map_err(|e| e.to_string())?;
    temp.as_file().sync_all().map_err(|e| e.to_string())?;
    temp.persist(path).map_err(|e| e.to_string())?;
    Ok(())
}

pub(crate) fn media_type(path: &Path) -> Option<&'static str> {
    match path.extension()?.to_str()?.to_ascii_lowercase().as_str() {
        "mp4" | "m4v" => Some("video/mp4"),
        "webm" => Some("video/webm"),
        "mov" => Some("video/quicktime"),
        "avi" => Some("video/x-msvideo"),
        _ => None,
    }
}

pub(crate) fn require_local_drive(path: &Path) -> std::io::Result<()> {
    if let Some(Component::Prefix(prefix)) = path.components().next() {
        if let Prefix::Disk(letter) | Prefix::VerbatimDisk(letter) = prefix.kind() {
            let root = [u16::from(letter), u16::from(b':'), u16::from(b'\\'), 0];
            if path.is_absolute()
                && matches!(
                    unsafe { GetDriveTypeW(root.as_ptr()) },
                    DRIVE_FIXED | DRIVE_REMOVABLE | DRIVE_CDROM | DRIVE_RAMDISK
                )
            {
                return Ok(());
            }
        }
    }
    Err(std::io::Error::new(
        std::io::ErrorKind::PermissionDenied,
        "Video must be on a local drive",
    ))
}

pub(crate) fn open_video(path: &Path) -> std::io::Result<File> {
    open_local_file(path, false)
}

pub(crate) fn open_plain_file(path: &Path) -> std::io::Result<File> {
    open_local_file(path, true)
}

fn open_local_file(path: &Path, reject_reparse: bool) -> std::io::Result<File> {
    require_local_drive(path)?;
    if path.canonicalize()? != path || !path.metadata()?.is_file() {
        return Err(std::io::Error::new(
            std::io::ErrorKind::PermissionDenied,
            "Video path changed",
        ));
    }
    let mut options = File::options();
    options.read(true);
    if reject_reparse {
        options.custom_flags(FILE_FLAG_OPEN_REPARSE_POINT);
    }
    let file = options.open(path)?;
    validate_opened_file(&file, path, reject_reparse)?;
    Ok(file)
}

pub(crate) fn validate_opened_file(
    file: &File,
    path: &Path,
    reject_reparse: bool,
) -> std::io::Result<()> {
    validate_opened_path(file, path, reject_reparse, false)
}

pub(crate) fn validate_opened_directory(file: &File, path: &Path) -> std::io::Result<()> {
    validate_opened_path(file, path, true, true)
}

fn validate_opened_path(
    file: &File,
    path: &Path,
    reject_reparse: bool,
    directory: bool,
) -> std::io::Result<()> {
    // Recheck the opened handle so a replaced junction cannot redirect a range read.
    let metadata = file.metadata()?;
    let correct_type = if directory {
        metadata.is_dir()
    } else {
        metadata.is_file()
    };
    if reject_reparse && metadata.file_attributes() & FILE_ATTRIBUTE_REPARSE_POINT != 0 {
        return Err(std::io::Error::new(
            std::io::ErrorKind::PermissionDenied,
            "Reparse point",
        ));
    }
    let mut resolved = vec![0; 32768];
    let count = unsafe {
        GetFinalPathNameByHandleW(
            file.as_raw_handle(),
            resolved.as_mut_ptr(),
            resolved.len() as u32,
            0,
        )
    } as usize;
    if count == 0
        || count >= resolved.len()
        || PathBuf::from(std::ffi::OsString::from_wide(&resolved[..count])) != path
        || !correct_type
    {
        return Err(std::io::Error::new(
            std::io::ErrorKind::PermissionDenied,
            "Video path changed",
        ));
    }
    Ok(())
}

pub(crate) fn link_confirmed(
    app: &AppHandle,
    id: &str,
    variant: &str,
    path: &Path,
) -> Result<(), String> {
    if !VARIANTS.contains(&variant) || media_type(path).is_none() {
        return Err("Invalid video link".into());
    }
    open_video(path).map_err(|e| e.to_string())?;
    update(
        app,
        id,
        variant,
        json!(path.to_str().ok_or("Unsupported filename")?),
    )
}

#[tauri::command]
pub fn video_info(app: AppHandle, id: String) -> Result<Value, String> {
    let record = read_record(&record_path(&app, &id)?)?;
    let mut info = json!({ "originalOffset": record["originalOffset"], "annotatedOffset": record["annotatedOffset"] });
    for variant in VARIANTS {
        if let Some(path) = record[variant].as_str().map(Path::new) {
            info[variant] = json!({
                "name": path.file_name().and_then(|name| name.to_str()),
                "available": open_video(path).is_ok(),
            });
        }
    }
    Ok(info)
}

pub(crate) fn open_linked_original(app: &AppHandle, id: &str) -> Result<Option<File>, String> {
    let path = record_path(app, id)?;
    let file = match crate::inbox::safe_path(&path).and_then(|path| open_plain_file(&path)) {
        Ok(file) => file,
        Err(error) if error.kind() == std::io::ErrorKind::NotFound => return Ok(None),
        Err(error) => return Err(error.to_string()),
    };
    let record: Value =
        serde_json::from_reader(file.take(128 * 1024)).map_err(|error| error.to_string())?;
    record["original"]
        .as_str()
        .map(|path| open_video(Path::new(path)).map_err(|error| error.to_string()))
        .transpose()
}

#[tauri::command]
pub async fn choose_video(app: AppHandle, id: String, variant: String) -> Result<bool, String> {
    if !VARIANTS.contains(&variant.as_str()) {
        return Err("Invalid video variant".into());
    }
    record_path(&app, &id)?;
    tauri::async_runtime::spawn_blocking(move || {
        let picked = app
            .dialog()
            .file()
            .add_filter("Video", &["mp4", "m4v", "webm", "mov", "avi"])
            .blocking_pick_file();
        let Some(picked) = picked else {
            return Ok(false);
        };
        let path = picked.into_path().map_err(|e| e.to_string())?;
        require_local_drive(&path).map_err(|e| e.to_string())?;
        let path = path.canonicalize().map_err(|e| e.to_string())?;
        if media_type(&path).is_none() || open_video(&path).is_err() {
            return Err("Video file unavailable".into());
        }
        let path = path.to_str().ok_or("Unsupported filename")?;
        update(&app, &id, &variant, json!(path))?;
        Ok(true)
    })
    .await
    .map_err(|e| e.to_string())?
}

#[tauri::command]
pub fn remove_video(app: AppHandle, id: String, variant: String) -> Result<(), String> {
    if !VARIANTS.contains(&variant.as_str()) {
        return Err("Invalid video variant".into());
    }
    update(&app, &id, &variant, Value::Null)
}

#[tauri::command]
pub fn video_offset(
    app: AppHandle,
    id: String,
    variant: String,
    offset: f64,
) -> Result<(), String> {
    if !VARIANTS.contains(&variant.as_str()) || !offset.is_finite() || offset < 0.0 {
        return Err("Invalid video offset".into());
    }
    update(&app, &id, &format!("{variant}Offset"), json!(offset))
}

#[tauri::command]
pub fn forget_videos(app: AppHandle, id: String) -> Result<(), String> {
    let lock = app.state::<VideoLock>();
    let _guard = lock.0.lock().map_err(|e| e.to_string())?;
    match fs::remove_file(record_path(&app, &id)?) {
        Ok(()) => Ok(()),
        Err(e) if e.kind() == std::io::ErrorKind::NotFound => Ok(()),
        Err(e) => Err(e.to_string()),
    }
}

#[tauri::command]
pub fn video_fullscreen(window: tauri::WebviewWindow, enabled: bool) -> Result<(), String> {
    window.set_fullscreen(enabled).map_err(|e| e.to_string())
}

fn byte_range(header: &str, len: u64) -> Option<(u64, u64)> {
    let ranges = HttpRange::parse(header, len).ok()?;
    let [range] = ranges.as_slice() else {
        return None;
    };
    (range.length > 0).then_some((range.start, range.length.min(CHUNK)))
}

pub fn serve(app: &AppHandle, request: Request<Vec<u8>>) -> Response<Vec<u8>> {
    let empty = |status| Response::builder().status(status).body(Vec::new()).unwrap();
    if request.method() != Method::GET && request.method() != Method::HEAD {
        return empty(405);
    }
    let Some((id, variant)) = request.uri().path().trim_start_matches('/').split_once('/') else {
        return empty(404);
    };
    if !VARIANTS.contains(&variant) {
        return empty(404);
    }
    let Ok(record) = record_path(app, id).and_then(|path| read_record(&path)) else {
        return empty(404);
    };
    let Some(path) = record[variant].as_str().map(Path::new) else {
        return empty(404);
    };
    let Some(mime) = media_type(path) else {
        return empty(404);
    };
    let Ok(mut file) = open_video(path) else {
        return empty(404);
    };
    let Ok(metadata) = file.metadata() else {
        return empty(404);
    };
    let len = metadata.len();
    let response = Response::builder()
        .header("Content-Type", mime)
        .header("Accept-Ranges", "bytes")
        .header("X-Content-Type-Options", "nosniff")
        .header("Cache-Control", "no-store");
    if request.method() == Method::HEAD {
        return response
            .header("Content-Length", len)
            .body(Vec::new())
            .unwrap();
    }
    let range = request.headers().get("Range");
    let (start, count, partial) = match range {
        Some(header) => match header
            .to_str()
            .ok()
            .and_then(|value| byte_range(value, len))
        {
            Some((start, count)) => (start, count, true),
            None => {
                return response
                    .status(416)
                    .header("Content-Range", format!("bytes */{len}"))
                    .body(Vec::new())
                    .unwrap()
            }
        },
        None if len <= CHUNK => (0, len, false),
        None => (0, CHUNK, true),
    };
    let mut bytes = vec![0; count as usize];
    if file
        .seek(SeekFrom::Start(start))
        .and_then(|_| file.read_exact(&mut bytes))
        .is_err()
    {
        return empty(404);
    }
    let response = if partial {
        response.status(206).header(
            "Content-Range",
            format!("bytes {start}-{}/{len}", start + count - 1),
        )
    } else {
        response
    };
    response
        .header("Content-Length", count)
        .body(bytes)
        .unwrap()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn rejects_unc_and_verbatim_unc_before_opening() {
        for path in [
            r"\\server\share\video.mp4",
            r"\\?\UNC\server\share\video.mp4",
        ] {
            assert_eq!(
                open_video(Path::new(path)).unwrap_err().kind(),
                std::io::ErrorKind::PermissionDenied
            );
        }
    }

    #[test]
    fn bounds_ranges_and_rejects_invalid_requests() {
        assert_eq!(byte_range("bytes=10-", 3 * CHUNK), Some((10, CHUNK)));
        assert_eq!(byte_range("bytes=-10", 20), Some((10, 10)));
        assert_eq!(byte_range("bytes=0-2,5-6", 20), None);
        assert_eq!(byte_range("bytes=20-", 20), None);
        assert_eq!(byte_range("bytes=0-", 0), None);
    }
}
