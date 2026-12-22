use serde::{Deserialize, Serialize};
use serde_json::{json, value::RawValue, Value};
use sha2::{Digest, Sha256};
use std::{
    fs::File,
    io::{self, BufReader, BufWriter, Read, Write},
    os::windows::{fs::OpenOptionsExt, io::AsRawHandle},
    path::Path,
    sync::{Arc, Mutex},
};
use tauri::{AppHandle, Manager};

use crate::{
    inbox::{plain_file, run_path, safe_path},
    video, video_timeline,
};

pub const NAME: &str = "calibration.json";
const MAX_BYTES: u64 = 64 * 1024 * 1024;
const MAX_FRAMES: usize = 350_000;
const MAX_IPC_BYTES: usize = 32 * 1024 * 1024;

#[derive(Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub struct Calibration {
    schema_version: u32,
    video_sha256: String,
    video: Video,
    lens: Lens,
    #[serde(deserialize_with = "bounded_frames")]
    frames: Vec<Frame>,
}

#[derive(Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
struct Video {
    width: u32,
    height: u32,
    fps: f64,
    frame_count: usize,
}

#[derive(Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
struct Lens {
    width: u32,
    height: u32,
    k1: f64,
}

#[derive(Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
struct Frame {
    frame_index: usize,
    #[serde(deserialize_with = "Deserialize::deserialize")]
    matrix_undistorted_pixel_to_metre: Option<[[f64; 3]; 3]>,
}

fn bounded_frames<'de, D, T>(deserializer: D) -> Result<Vec<T>, D::Error>
where
    D: serde::Deserializer<'de>,
    T: Deserialize<'de>,
{
    use serde::de::{Error, SeqAccess, Visitor};
    struct Frames<T>(std::marker::PhantomData<T>);
    impl<'de, T: Deserialize<'de>> Visitor<'de> for Frames<T> {
        type Value = Vec<T>;

        fn expecting(&self, formatter: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
            write!(formatter, "at most {MAX_FRAMES} frames")
        }

        fn visit_seq<A: SeqAccess<'de>>(self, mut sequence: A) -> Result<Vec<T>, A::Error> {
            let mut frames = Vec::new();
            while frames.len() < MAX_FRAMES {
                match sequence.next_element()? {
                    Some(frame) => frames.push(frame),
                    None => return Ok(frames),
                }
            }
            if sequence.next_element::<serde::de::IgnoredAny>()?.is_some() {
                return Err(A::Error::custom("Too many frames"));
            }
            Ok(frames)
        }
    }
    deserializer.deserialize_seq(Frames(std::marker::PhantomData))
}

// The spectral norm is the square root of the largest eigenvalue of A^T A.
// Jacobi rotations of column pairs diagonalize this symmetric 3x3 matrix.
fn spectral_norm(matrix: [[f64; 3]; 3]) -> f64 {
    let mut gram = [[0.0; 3]; 3];
    for (i, row) in gram.iter_mut().enumerate() {
        for (j, coefficient) in row.iter_mut().enumerate() {
            *coefficient = matrix.iter().map(|row| row[i] * row[j]).sum();
        }
    }
    for _ in 0..12 {
        for (p, q) in [(0, 1), (0, 2), (1, 2)] {
            if gram[p][q].abs() <= f64::EPSILON * gram[p][p].max(gram[q][q]) {
                continue;
            }
            let theta = 0.5 * (2.0 * gram[p][q]).atan2(gram[q][q] - gram[p][p]);
            let (s, c) = theta.sin_cos();
            let (pp, pq, qq) = (gram[p][p], gram[p][q], gram[q][q]);
            gram[p][p] = c * c * pp - 2.0 * s * c * pq + s * s * qq;
            gram[q][q] = s * s * pp + 2.0 * s * c * pq + c * c * qq;
            gram[p][q] = 0.0;
            gram[q][p] = 0.0;
            let r = 3 - p - q;
            (gram[r][p], gram[r][q]) = (
                c * gram[r][p] - s * gram[r][q],
                s * gram[r][p] + c * gram[r][q],
            );
            gram[p][r] = gram[r][p];
            gram[q][r] = gram[r][q];
        }
    }
    gram[0][0].max(gram[1][1]).max(gram[2][2]).sqrt()
}

fn stable(matrix: [[f64; 3]; 3]) -> bool {
    let max = matrix.iter().flatten().map(|v| v.abs()).fold(0.0, f64::max);
    if max == 0.0 || !matrix.iter().flatten().all(|v| v.is_finite()) {
        return false;
    }
    let a = matrix.map(|row| row.map(|v| v / max));
    let mut adj = [[0.0; 3]; 3];
    for (i, row) in adj.iter_mut().enumerate() {
        for (j, coefficient) in row.iter_mut().enumerate() {
            let (r, s) = ((j + 1) % 3, (j + 2) % 3);
            let (t, u) = ((i + 1) % 3, (i + 2) % 3);
            *coefficient = a[r][t] * a[s][u] - a[r][u] * a[s][t];
        }
    }
    let det: f64 = (0..3).map(|i| a[0][i] * adj[i][0]).sum();
    let inverse = adj.map(|row| row.map(|v| v / det));
    det != 0.0
        && inverse.iter().flatten().all(|v| v.is_finite())
        && spectral_norm(a) * spectral_norm(inverse) <= 1e8
}

#[derive(Deserialize)]
struct Tracking {
    match_info: TrackingInfo,
    #[serde(deserialize_with = "bounded_frames")]
    frames: Vec<TrackingFrame>,
}

#[derive(Deserialize)]
struct TrackingInfo {
    frame_rate: f64,
    resolution: Resolution,
}

#[derive(Deserialize)]
struct Resolution {
    width: u32,
    height: u32,
}

#[derive(Deserialize)]
struct TrackingFrame {
    frame_id: usize,
}

fn validate(
    data: &Calibration,
    tracking: &Tracking,
    known_hash: Option<&str>,
) -> Result<(), &'static str> {
    let Video {
        width,
        height,
        fps,
        frame_count,
    } = data.video;
    if data.schema_version != 1
        || !valid_hash(&data.video_sha256)
        || !(1..=16_384).contains(&width)
        || !(1..=16_384).contains(&height)
        || !(0.0 < fps && fps <= 1_000.0)
        || !(1..=MAX_FRAMES).contains(&frame_count)
        || (width, height) != (data.lens.width, data.lens.height)
        || !(-0.25..=0.25).contains(&data.lens.k1)
    {
        return Err("invalidCalibration");
    }
    if known_hash.is_some_and(|hash| hash != data.video_sha256) {
        return Err("videoMismatch");
    }
    if tracking.frames.is_empty()
        || tracking.frames.len() > frame_count
        || (fps - tracking.match_info.frame_rate).abs() > 0.001
        || width != tracking.match_info.resolution.width
        || height != tracking.match_info.resolution.height
    {
        return Err("frameMismatch");
    }
    let mut previous = 0;
    for frame in &data.frames {
        let index = frame.frame_index;
        if index <= previous
            || tracking
                .frames
                .get(index - 1)
                .is_none_or(|f| f.frame_id != index)
        {
            return Err("frameMismatch");
        }
        if frame
            .matrix_undistorted_pixel_to_metre
            .is_some_and(|matrix| !stable(matrix))
        {
            return Err("invalidMatrix");
        }
        previous = index;
    }
    if !tracking
        .frames
        .iter()
        .enumerate()
        .all(|(i, frame)| frame.frame_id == i + 1)
    {
        return Err("frameMismatch");
    }
    Ok(())
}

fn valid_hash(hash: &str) -> bool {
    hash.len() == 64
        && hash
            .bytes()
            .all(|b| b.is_ascii_digit() || (b'a'..=b'f').contains(&b))
}

fn read(run: &Path, name: &Value) -> Result<Calibration, &'static str> {
    if name != NAME {
        return Err("invalidCalibrationReference");
    }
    let file = plain_file(&run.join(NAME)).map_err(|error| {
        if error.kind() == io::ErrorKind::NotFound {
            "missingCalibration"
        } else {
            "invalidCalibrationFile"
        }
    })?;
    if file.metadata().map_err(|_| "invalidCalibrationFile")?.len() > MAX_BYTES {
        return Err("calibrationTooLarge");
    }
    let bytes = read_bounded(file, MAX_BYTES)?;
    check_structure(&bytes)?;
    serde_json::from_slice(&bytes).map_err(|_| "invalidCalibration")
}

fn read_bounded(reader: impl Read, limit: u64) -> Result<Vec<u8>, &'static str> {
    let mut bytes = Vec::new();
    reader
        .take(limit + 1)
        .read_to_end(&mut bytes)
        .map_err(|_| "invalidCalibrationFile")?;
    if bytes.len() as u64 > limit {
        return Err("calibrationTooLarge");
    }
    Ok(bytes)
}

fn check_structure(bytes: &[u8]) -> Result<(), &'static str> {
    let mut depth: u32 = 0;
    let mut string_start = None;
    let mut escaped = false;
    for (position, &byte) in bytes.iter().enumerate() {
        if let Some(start) = string_start {
            if position - start > 4097 {
                return Err("invalidCalibration");
            }
            match (byte, escaped) {
                (b'"', false) => string_start = None,
                _ => escaped = byte == b'\\' && !escaped,
            }
        } else {
            match byte {
                b'"' => string_start = Some(position),
                b'[' | b'{' => {
                    depth += 1;
                    if depth > 5 {
                        return Err("invalidCalibration");
                    }
                }
                b']' | b'}' => depth = depth.checked_sub(1).ok_or("invalidCalibration")?,
                _ => {}
            }
        }
    }
    Ok(())
}

pub fn prepare(
    run: &Path,
    descriptor: &Value,
    tracking_file: &File,
    original: Option<&Path>,
) -> Result<Calibration, &'static str> {
    let reference = descriptor
        .get("calibration_file")
        .ok_or("missingCalibration")?;
    let calibration = read(run, reference)?;
    let tracking = serde_json::from_reader(BufReader::new(
        tracking_file.take(crate::inbox::TRACKING_MAX),
    ))
    .map_err(|_| "frameMismatch")?;
    let hash = original
        .map(|path| {
            let file = plain_file(path).map_err(|_| "videoUnavailable")?;
            video_hash(file)
        })
        .transpose()?;
    let source = &descriptor["source_video"];
    let whole_file_fingerprint = (source["fingerprint_algorithm"] == "head_tail_64k_v1")
        .then(|| full_fingerprint(&source["file_size_bytes"], &source["fingerprint_sha256"]))
        .flatten();
    validate(
        &calibration,
        &tracking,
        hash.as_deref().or(whole_file_fingerprint),
    )?;
    Ok(calibration)
}

fn video_hash(mut file: File) -> Result<String, &'static str> {
    cached_verification(&mut file, "", &VIDEO_CACHE, "videoUnavailable", |file| {
        let mut hash = Sha256::new();
        io::copy(file, &mut hash).map_err(|_| "videoUnavailable")?;
        Ok(format!("{:x}", hash.finalize()))
    })
}

#[derive(PartialEq, Eq)]
struct FileStamp {
    volume: u64,
    id: [u8; 16],
    length: u64,
    written: i64,
    changed: i64,
}

fn file_stamp(file: &File) -> Option<FileStamp> {
    use windows_sys::Win32::Storage::FileSystem::{
        FileBasicInfo, FileIdInfo, GetFileInformationByHandleEx, FILE_BASIC_INFO, FILE_ID_INFO,
    };
    let mut id = std::mem::MaybeUninit::<FILE_ID_INFO>::uninit();
    let mut basic = std::mem::MaybeUninit::<FILE_BASIC_INFO>::uninit();
    // Both buffers are read only after Windows reports success.
    unsafe {
        let handle = file.as_raw_handle();
        if GetFileInformationByHandleEx(
            handle,
            FileIdInfo,
            id.as_mut_ptr().cast(),
            size_of::<FILE_ID_INFO>() as u32,
        ) == 0
            || GetFileInformationByHandleEx(
                handle,
                FileBasicInfo,
                basic.as_mut_ptr().cast(),
                size_of::<FILE_BASIC_INFO>() as u32,
            ) == 0
        {
            return None;
        }
        let id = id.assume_init();
        let basic = basic.assume_init();
        Some(FileStamp {
            volume: id.VolumeSerialNumber,
            id: id.FileId.Identifier,
            length: file.metadata().ok()?.len(),
            written: basic.LastWriteTime,
            changed: basic.ChangeTime,
        })
    }
}

type VerificationCache<T> = Mutex<Option<(FileStamp, String, T)>>;
static VIDEO_CACHE: VerificationCache<String> = Mutex::new(None);
static TRACKING_CACHE: VerificationCache<Arc<Tracking>> = Mutex::new(None);

fn cached_verification<T: Clone>(
    file: &mut File,
    binding: &str,
    cache: &VerificationCache<T>,
    changed_reason: &'static str,
    verify: impl FnOnce(&mut File) -> Result<T, &'static str>,
) -> Result<T, &'static str> {
    let Some(stamp) = file_stamp(file) else {
        return verify(file);
    };
    if let Ok(cache) = cache.lock() {
        if let Some((previous, key, value)) = cache.as_ref() {
            if stamp == *previous && binding == key {
                return Ok(value.clone());
            }
        }
    }
    let verified = verify(file)?;
    if file_stamp(file).as_ref() != Some(&stamp) {
        return Err(changed_reason);
    }
    if let Ok(mut cache) = cache.lock() {
        *cache = Some((stamp, binding.to_owned(), verified.clone()));
    }
    Ok(verified)
}

fn full_fingerprint<'a>(size: &Value, fingerprint: &'a Value) -> Option<&'a str> {
    if size.as_u64().is_some_and(|size| size <= 128 * 1024) {
        fingerprint.as_str().filter(|hash| valid_hash(hash))
    } else {
        None
    }
}

fn entry_dir(app: &AppHandle, id: &str) -> Result<std::path::PathBuf, &'static str> {
    let root = std::env::var_os("TATICANALYTICS_LIBRARY_DIRECTORY")
        .map(std::path::PathBuf::from)
        .or_else(|| {
            app.path()
                .home_dir()
                .ok()
                .map(|home| home.join(".taticanalytics/library"))
        })
        .ok_or("invalidLibraryDirectory")?;
    let root = safe_path(&root).map_err(|_| "invalidLibraryDirectory")?;
    run_path(&root, id).map_err(|_| "invalidLibraryDirectory")
}

pub fn save(
    app: &AppHandle,
    id: &str,
    hash: &str,
    calibration: &Calibration,
) -> Result<(), &'static str> {
    let entry = entry_dir(app, id)?;
    save_revision(&entry, hash, calibration)
}

fn save_revision(entry: &Path, hash: &str, calibration: &Calibration) -> Result<(), &'static str> {
    if !valid_hash(hash) {
        return Err("frameMismatch");
    }
    // Separate revisions so an older concurrent import cannot overwrite the
    // calibration for a replacement with a different tracking hash.
    let directory = entry.join(format!("calibration-{hash}"));
    match std::fs::create_dir(&directory) {
        Ok(()) => {}
        Err(error) if error.kind() == io::ErrorKind::AlreadyExists => {}
        Err(_) => return Err("calibrationStorageFailed"),
    }
    let directory =
        run_path(entry, &format!("calibration-{hash}")).map_err(|_| "calibrationStorageFailed")?;
    let mut temp =
        tempfile::NamedTempFile::new_in(&directory).map_err(|_| "calibrationStorageFailed")?;
    {
        let mut writer = BufWriter::new(temp.as_file_mut());
        serde_json::to_writer(&mut writer, calibration).map_err(|_| "calibrationStorageFailed")?;
        writer.flush().map_err(|_| "calibrationStorageFailed")?;
    }
    temp.as_file()
        .sync_all()
        .map_err(|_| "calibrationStorageFailed")?;
    temp.persist(directory.join(NAME))
        .map_err(|_| "calibrationStorageFailed")?;
    Ok(())
}

pub fn remove_revision(app: &AppHandle, id: &str, hash: &str) {
    if let Ok(entry) = entry_dir(app, id) {
        remove_revision_copy(&entry, hash);
    }
}

fn remove_revision_copy(entry: &Path, hash: &str) {
    if !valid_hash(hash) {
        return;
    }
    if let Ok(directory) = run_path(entry, &format!("calibration-{hash}")) {
        match remove_revision_file(&directory.join(NAME)) {
            Ok(()) => {}
            Err(error) if error.kind() == io::ErrorKind::NotFound => {}
            Err(_) => return,
        }
        // Windows refuses a directory disposition while any entries remain.
        let _ = remove_revision_path(&directory, true);
    }
}

fn remove_revision_file(path: &Path) -> io::Result<()> {
    remove_revision_path(path, false)
}

fn remove_revision_path(path: &Path, directory: bool) -> io::Result<()> {
    use windows_sys::Win32::Storage::FileSystem::{
        FileDispositionInfo, SetFileInformationByHandle, DELETE, FILE_DISPOSITION_INFO,
        FILE_FLAG_BACKUP_SEMANTICS, FILE_FLAG_OPEN_REPARSE_POINT, FILE_READ_ATTRIBUTES,
    };
    let file = File::options()
        .access_mode(DELETE | FILE_READ_ATTRIBUTES)
        .custom_flags(FILE_FLAG_OPEN_REPARSE_POINT | FILE_FLAG_BACKUP_SEMANTICS)
        .open(path)?;
    if directory {
        video::validate_opened_directory(&file, path)?;
    } else {
        video::validate_opened_file(&file, path, true)?;
    }
    let disposition = FILE_DISPOSITION_INFO { DeleteFile: 1 };
    // Delete the checked file by handle, so a subsequent rename cannot redirect removal.
    let removed = unsafe {
        SetFileInformationByHandle(
            file.as_raw_handle(),
            FileDispositionInfo,
            (&disposition as *const FILE_DISPOSITION_INFO).cast(),
            size_of::<FILE_DISPOSITION_INFO>() as u32,
        )
    };
    if removed == 0 {
        return Err(io::Error::last_os_error());
    }
    Ok(())
}

fn load(app: &AppHandle, id: &str, entry: &Value) -> Result<LibraryResponse, &'static str> {
    let hash = entry["trackingSha256"]
        .as_str()
        .filter(|hash| valid_hash(hash))
        .ok_or("frameMismatch")?;
    let directory = entry_dir(app, id)?;
    let (calibration, tracking) = read_revision(&directory, hash)?;
    let linked = video::open_linked_original(app, id).map_err(|_| "videoUnavailable")?;
    verified_response(calibration, &tracking, entry, linked)
}

fn verified_response(
    calibration: Calibration,
    tracking: &Tracking,
    entry: &Value,
    linked: Option<File>,
) -> Result<LibraryResponse, &'static str> {
    // The clone shares the opened file, so the timeline is read from the bytes that were hashed.
    let timeline = linked
        .as_ref()
        .map(File::try_clone)
        .transpose()
        .map_err(|_| "videoUnavailable")?;
    let hash = linked.map(video_hash).transpose()?;
    let source = &entry["sourceVideo"];
    let recorded = full_fingerprint(&source["fileSizeBytes"], &source["fingerprintSha256"]);
    validate(&calibration, tracking, hash.as_deref().or(recorded))?;
    let compared = if hash.is_some() {
        "linkedOriginal"
    } else if recorded.is_some() {
        "recordedFullDigest"
    } else {
        "none"
    };
    let presentation_times = timeline
        .filter(|_| tracking.frames.len() == calibration.video.frame_count)
        .and_then(|mut file| {
            video_timeline::presentation_times(&mut file, calibration.video.frame_count)
        })
        .map(|times| serde_json::value::to_raw_value(&times))
        .transpose()
        .map_err(|_| "invalidCalibration")?;
    let calibration =
        serde_json::value::to_raw_value(&calibration).map_err(|_| "invalidCalibration")?;
    // Reserve space for the fixed response fields as well as the sidecar.
    if calibration.get().len() > MAX_IPC_BYTES - 256 {
        return Err("calibrationTooLarge");
    }
    let presentation_times = presentation_times
        .filter(|times| times.get().len() <= MAX_IPC_BYTES - 256 - calibration.get().len());
    Ok(LibraryResponse::Available {
        calibration,
        video_verified: hash.is_some(),
        presentation_times,
        video_digest_comparison: compared,
    })
}

fn read_revision(
    directory: &Path,
    hash: &str,
) -> Result<(Calibration, Arc<Tracking>), &'static str> {
    let sidecar_dir =
        run_path(directory, &format!("calibration-{hash}")).map_err(|_| "missingCalibration")?;
    let calibration = read(&sidecar_dir, &json!(NAME))?;
    let metadata: Value = serde_json::from_reader(
        plain_file(&directory.join("metadata.json"))
            .map_err(|_| "frameMismatch")?
            .take(64 * 1024),
    )
    .map_err(|_| "frameMismatch")?;
    if metadata["sha256"] != hash {
        return Err("frameMismatch");
    }
    let tracking_name = match metadata["revision"].as_str() {
        None if metadata["revision"].is_null() => "tracking.json".to_owned(),
        Some(revision)
            if revision.len() == 36
                && revision.bytes().enumerate().all(|(i, b)| {
                    if matches!(i, 8 | 13 | 18 | 23) {
                        b == b'-'
                    } else {
                        b.is_ascii_hexdigit()
                    }
                }) =>
        {
            format!("{revision}.json")
        }
        _ => return Err("frameMismatch"),
    };
    let mut file = plain_file(&directory.join(tracking_name)).map_err(|_| "frameMismatch")?;
    let tracking =
        cached_verification(&mut file, hash, &TRACKING_CACHE, "frameMismatch", |file| {
            let mut digest = Sha256::new();
            let mut limited = file.take(crate::inbox::TRACKING_MAX + 1);
            let mut reader = BufReader::new(HashReader {
                source: &mut limited,
                digest: &mut digest,
            });
            let tracking = serde_json::from_reader(&mut reader).map_err(|_| "frameMismatch")?;
            if limited.limit() == 0 || format!("{:x}", digest.finalize()) != hash {
                return Err("frameMismatch");
            }
            Ok(Arc::new(tracking))
        })?;
    Ok((calibration, tracking))
}

struct HashReader<'a, R> {
    source: R,
    digest: &'a mut Sha256,
}

impl<R: Read> Read for HashReader<'_, R> {
    fn read(&mut self, buffer: &mut [u8]) -> io::Result<usize> {
        let n = self.source.read(buffer)?;
        self.digest.update(&buffer[..n]);
        Ok(n)
    }
}

#[derive(Serialize)]
#[serde(
    tag = "status",
    rename_all = "camelCase",
    rename_all_fields = "camelCase"
)]
pub enum LibraryResponse {
    Available {
        calibration: Box<RawValue>,
        video_verified: bool,
        presentation_times: Option<Box<RawValue>>,
        video_digest_comparison: &'static str,
    },
    Disabled {
        reason: &'static str,
    },
}

pub fn library_response(app: &AppHandle, id: &str, entry: &Value) -> LibraryResponse {
    load(app, id, entry).unwrap_or_else(|reason| LibraryResponse::Disabled { reason })
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::{fs, process::Command};

    const EXAMPLE: &str =
        include_str!("../../../docs/reference/examples/calibration-sidecar-v1.json");

    fn tracking() -> Tracking {
        serde_json::from_value(json!({
            "match_info": {"frame_rate": 30, "resolution": {"width": 640, "height": 360}},
            "frames": [{"frame_id": 1}, {"frame_id": 2}],
        }))
        .unwrap()
    }

    fn check(value: Value) -> Result<(), &'static str> {
        let data = serde_json::from_value(value).map_err(|_| "invalidCalibration")?;
        validate(&data, &tracking(), None)
    }

    #[test]
    fn verification_cache_hits_invalidates_and_evicts() {
        let temp = tempfile::tempdir().unwrap();
        let video = temp.path().join("video.mp4");
        let other_video = temp.path().join("other.mp4");
        let tracking = temp.path().join("tracking.json");
        for path in [&video, &other_video, &tracking] {
            fs::write(path, b"initial").unwrap();
        }
        let videos = Mutex::new(None);
        let revisions = Mutex::new(None);
        let mut checks = 0;
        let mut lookup = |path: &Path, binding: &str, cache: &VerificationCache<usize>| {
            let mut file = File::open(path).unwrap();
            cached_verification(&mut file, binding, cache, "changed", |_| {
                checks += 1;
                Ok(checks)
            })
            .unwrap()
        };
        assert_eq!(lookup(&video, "", &videos), 1);
        assert_eq!(lookup(&video, "", &videos), 1);
        assert_eq!(lookup(&tracking, "revision", &revisions), 2);
        assert_eq!(lookup(&tracking, "revision", &revisions), 2);
        fs::write(&video, b"updated video").unwrap();
        assert_eq!(lookup(&video, "", &videos), 3);
        fs::write(&tracking, b"updated tracking").unwrap();
        assert_eq!(lookup(&tracking, "revision", &revisions), 4);
        assert_eq!(lookup(&tracking, "other revision", &revisions), 5);
        assert_eq!(lookup(&other_video, "", &videos), 6);
        assert_eq!(lookup(&video, "", &videos), 7);
    }

    #[test]
    fn removes_only_the_sidecar_and_its_empty_revision_directory() {
        let temp = tempfile::tempdir().unwrap();
        let entry = safe_path(temp.path()).unwrap();
        let hash = "a".repeat(64);
        let directory = entry.join(format!("calibration-{hash}"));
        fs::create_dir(&directory).unwrap();
        let sidecar = directory.join(NAME);
        let other = directory.join("keep.json");
        fs::write(&sidecar, EXAMPLE).unwrap();
        fs::write(&other, b"keep").unwrap();
        remove_revision_copy(&entry, "../unrelated");
        assert!(sidecar.is_file());
        remove_revision_copy(&entry, &hash);
        assert!(!sidecar.exists());
        assert_eq!(fs::read(&other).unwrap(), b"keep");
        fs::remove_file(&other).unwrap();
        remove_revision_copy(&entry, &hash);
        assert!(!directory.exists());

        let target = entry.join("target");
        fs::create_dir(&target).unwrap();
        fs::write(target.join(NAME), EXAMPLE).unwrap();
        create_junction(
            &temp.path().join(format!("calibration-{hash}")),
            &temp.path().join("target"),
        );
        remove_revision_copy(&entry, &hash);
        assert!(directory.is_dir());
        assert!(target.join(NAME).is_file());
        assert!(remove_revision_path(&directory, true).is_err());

        let other_hash = "b".repeat(64);
        let other_directory = entry.join(format!("calibration-{other_hash}"));
        fs::create_dir(&other_directory).unwrap();
        let junction_sidecar = temp
            .path()
            .join(format!("calibration-{other_hash}"))
            .join(NAME);
        create_junction(&junction_sidecar, &temp.path().join("target"));
        remove_revision_copy(&entry, &other_hash);
        assert!(junction_sidecar.is_dir());
        assert!(target.join(NAME).is_file());
    }

    fn create_junction(junction: &Path, target: &Path) {
        let result = Command::new("cmd")
            .args(["/d", "/c", "mklink", "/J"])
            .arg(junction)
            .arg(target)
            .output()
            .unwrap();
        assert!(result.status.success());
    }

    #[test]
    fn validates_synthetic_projection_and_source_binding() {
        let data: Calibration = serde_json::from_str(EXAMPLE).unwrap();
        assert_eq!(validate(&data, &tracking(), Some(&"0".repeat(64))), Ok(()));
        assert_eq!(
            validate(&data, &tracking(), Some(&"1".repeat(64))),
            Err("videoMismatch")
        );
        let mut misaligned = tracking();
        misaligned.frames[0].frame_id = 2;
        assert_eq!(validate(&data, &misaligned, None), Err("frameMismatch"));
        assert!(stable([[1., 10., 0.], [0., 1., 0.], [0., 0., 0.01]]));
        assert!(stable([[1., 0., 0.], [0., 1., 0.], [0., 0., 1e-8]]));
        for scale in [1e-300, 1e300] {
            assert!(stable([[scale, 0., 0.], [0., scale, 0.], [0., 0., scale]]));
        }
        for k1 in [-0.25, 0.25] {
            let mut data: Calibration = serde_json::from_str(EXAMPLE).unwrap();
            data.lens.k1 = k1;
            assert_eq!(validate(&data, &tracking(), None), Ok(()));
        }
    }

    #[test]
    fn response_requires_a_verified_playback_file() {
        let file = tempfile::NamedTempFile::new().unwrap();
        fs::write(file.path(), b"original video").unwrap();
        let digest = format!("{:x}", Sha256::digest(b"original video"));
        let example = EXAMPLE.replace(&"0".repeat(64), &digest);
        let sample =
            json!({"sourceVideo": {"fileSizeBytes": 128 * 1024 + 1, "fingerprintSha256": digest}});
        let mut recorded = sample.clone();
        recorded["sourceVideo"]["fileSizeBytes"] = json!(128 * 1024);
        for (linked, entry, verified, comparison) in [
            (None, &sample, false, "none"),
            (None, &recorded, false, "recordedFullDigest"),
            (
                Some(file.reopen().unwrap()),
                &sample,
                true,
                "linkedOriginal",
            ),
        ] {
            let data = serde_json::from_str(&example).unwrap();
            let response = verified_response(data, &tracking(), entry, linked).unwrap();
            let wire: Value =
                serde_json::from_str(&serde_json::to_string(&response).unwrap()).unwrap();
            assert_eq!(wire["status"], "available");
            assert_eq!(wire["videoVerified"], verified);
            // These bytes are not a movie, so the frame timeline cannot be proven.
            assert!(wire["presentationTimes"].is_null());
            assert_eq!(wire["videoDigestComparison"], comparison);
            assert!(wire["calibration"].is_object());
        }
        fs::write(file.path(), b"altered video!").unwrap();
        assert_eq!(
            verified_response(
                serde_json::from_str(&example).unwrap(),
                &tracking(),
                &sample,
                Some(file.reopen().unwrap())
            )
            .err(),
            Some("videoMismatch"),
        );
    }

    #[test]
    fn presentation_times_require_tracking_to_cover_every_video_frame() {
        let file = tempfile::NamedTempFile::new().unwrap();
        let movie = video_timeline::tests::four_frame_fixture();
        fs::write(file.path(), &movie).unwrap();
        let digest = format!("{:x}", Sha256::digest(&movie));
        let entry = json!({});
        let mut tracking = tracking();
        tracking.match_info.frame_rate = 25.0;
        for count in [2, 4] {
            let mut calibration: Calibration = serde_json::from_str(EXAMPLE).unwrap();
            calibration.video.frame_count = 4;
            calibration.video.fps = 25.0;
            calibration.video_sha256.clone_from(&digest);
            for frame_id in tracking.frames.len() + 1..=count {
                tracking.frames.push(TrackingFrame { frame_id });
            }
            let response =
                verified_response(calibration, &tracking, &entry, Some(file.reopen().unwrap()))
                    .unwrap();
            let wire = serde_json::to_value(response).unwrap();
            assert_eq!(wire["status"], "available");
            assert_eq!(wire["videoVerified"], true);
            let expected = if count == 4 {
                json!([0.0, 0.04, 0.08, 0.12])
            } else {
                Value::Null
            };
            assert_eq!(wire["presentationTimes"], expected);
        }
    }

    #[test]
    fn reopens_and_validates_the_library_revision() {
        let temp = tempfile::tempdir().unwrap();
        let entry = safe_path(temp.path()).unwrap();
        let bytes = br#"{"match_info":{"frame_rate":30,"resolution":{"width":640,"height":360}},"frames":[{"frame_id":1},{"frame_id":2}]}"#;
        let hash = format!("{:x}", Sha256::digest(bytes));
        let revision = "12345678-1234-1234-1234-123456789abc";
        fs::write(
            entry.join("metadata.json"),
            json!({ "sha256": hash, "revision": revision }).to_string(),
        )
        .unwrap();
        let tracking_file = entry.join(format!("{revision}.json"));
        fs::write(&tracking_file, bytes).unwrap();
        let folder = entry.join(format!("calibration-{hash}"));
        let sidecar = folder.join(NAME);
        save_revision(&entry, &hash, &serde_json::from_str(EXAMPLE).unwrap()).unwrap();
        let (data, tracking) = read_revision(&entry, &hash).unwrap();
        assert_eq!(validate(&data, &tracking, None), Ok(()));
        fs::write(&sidecar, EXAMPLE.replace("0.01", "0.3")).unwrap();
        let (data, tracking) = read_revision(&entry, &hash).unwrap();
        assert_eq!(validate(&data, &tracking, None), Err("invalidCalibration"));
        fs::write(tracking_file, [bytes.as_slice(), b" "].concat()).unwrap();
        assert_eq!(read_revision(&entry, &hash).err(), Some("frameMismatch"));
        for metadata in [
            json!({"sha256": "0".repeat(64), "revision": revision}),
            json!({"sha256": hash, "revision": "../tracking"}),
        ] {
            fs::write(entry.join("metadata.json"), metadata.to_string()).unwrap();
            assert_eq!(read_revision(&entry, &hash).err(), Some("frameMismatch"));
        }
        remove_revision_file(&sidecar).unwrap();
        assert!(!sidecar.exists());
    }

    #[test]
    fn rejects_invalid_dimensions_matrices_and_indices() {
        let original: Value = serde_json::from_str(EXAMPLE).unwrap();
        for (pointer, replacement) in [
            ("/video/width", json!(0)),
            ("/lens/height", json!(-1)),
            ("/lens/k1", json!(0.251)),
            ("/frames/1/frame_index", json!(1)),
            ("/frames/1/frame_index", json!(3)),
            ("/frames/0/frame_index", json!(2)),
            (
                "/frames/0/matrix_undistorted_pixel_to_metre",
                json!([[1, 0, 0], [0, 1, 0], [0, 0, 0]]),
            ),
            (
                "/frames/0/matrix_undistorted_pixel_to_metre",
                json!([[1, 0, 0], [0, 1, 0], [0, 0, 1e-9]]),
            ),
            (
                "/frames/0/matrix_undistorted_pixel_to_metre",
                json!([[1, 0], [0, 1]]),
            ),
            (
                "/frames/0/matrix_undistorted_pixel_to_metre",
                json!([[1, 0, 0, 0], [0, 1, 0, 0], [0, 0, 1, 0]]),
            ),
        ] {
            let mut value = original.clone();
            *value.pointer_mut(pointer).unwrap() = replacement;
            assert!(check(value).is_err(), "{pointer}");
        }
        let mut reversed = original;
        reversed["frames"].as_array_mut().unwrap().reverse();
        assert_eq!(check(reversed), Err("frameMismatch"));
    }

    #[test]
    fn rejects_malformed_json_and_unbounded_reads() {
        let temp = tempfile::tempdir().unwrap();
        let root = safe_path(temp.path()).unwrap();
        let file = root.join(NAME);
        fs::write(&file, EXAMPLE).unwrap();
        assert!(read(&root, &json!(NAME)).is_ok());
        for candidate in [
            EXAMPLE.replace("\"k1\": 0.01", "\"k1\": 0.0, \"k1\": 0.01"),
            EXAMPLE.replace("0.01", "NaN"),
            EXAMPLE.replace("0.01", "Infinity"),
            EXAMPLE.replace("0.01", "1e999"),
            EXAMPLE.replace(", \"matrix_undistorted_pixel_to_metre\": null", ""),
            EXAMPLE.replace("\"k1\"", "\"unexpected\""),
        ] {
            fs::write(&file, candidate).unwrap();
            assert_eq!(read(&root, &json!(NAME)).err(), Some("invalidCalibration"));
        }
        File::options()
            .write(true)
            .open(&file)
            .unwrap()
            .set_len(MAX_BYTES + 1)
            .unwrap();
        assert_eq!(read(&root, &json!(NAME)).err(), Some("calibrationTooLarge"));
    }

    #[test]
    fn independently_bounds_structure_frames_and_stream_bytes() {
        let valid_depth = br#"{"payload":[[[[0]]]]}"#;
        let too_deep = br#"{"payload":[[[[[0]]]]]}"#;
        assert!(serde_json::from_slice::<Value>(too_deep).is_ok());
        assert_eq!(check_structure(valid_depth), Ok(()));
        assert_eq!(check_structure(too_deep), Err("invalidCalibration"));
        for (size, outcome) in [(4096, Ok(())), (4097, Err("invalidCalibration"))] {
            let json = serde_json::to_vec(&json!({"payload": "x".repeat(size)})).unwrap();
            assert_eq!(check_structure(&json), outcome);
        }
        let mut stream = std::io::Cursor::new([b'x'; 256]);
        assert_eq!(read_bounded(&mut stream, 128), Err("calibrationTooLarge"));
        assert_eq!(stream.position(), 129);
        assert_eq!(read_bounded(&b"123"[..], 3).unwrap(), b"123");
        #[derive(Deserialize)]
        struct Limited(#[serde(deserialize_with = "bounded_frames")] Vec<u8>);
        let encoded = serde_json::to_vec(&vec![0u8; MAX_FRAMES]).unwrap();
        assert_eq!(
            serde_json::from_slice::<Limited>(&encoded).unwrap().0.len(),
            MAX_FRAMES
        );
        let encoded = serde_json::to_vec(&vec![0u8; MAX_FRAMES + 1]).unwrap();
        assert!(serde_json::from_slice::<Limited>(&encoded).is_err());
    }

    #[test]
    fn rejects_windows_aliases_and_reparse_points() {
        let temp = tempfile::tempdir().unwrap();
        let root = safe_path(temp.path()).unwrap();
        for name in [
            "CON.json",
            "NUL.json",
            "COM1.json",
            "calibration.json:ads",
            "calibration.json.",
            "calibration.json ",
            "../calibration.json",
        ] {
            assert_eq!(
                read(&root, &json!(name)).err(),
                Some("invalidCalibrationReference")
            );
        }
        let target = temp.path().join("target");
        fs::create_dir(&target).unwrap();
        fs::write(target.join(NAME), EXAMPLE).unwrap();
        let junction = temp.path().join("junction");
        create_junction(&junction, &target);
        assert_eq!(
            read(&root.join("junction"), &json!(NAME)).err(),
            Some("invalidCalibrationFile")
        );

        use std::os::windows::fs::OpenOptionsExt;
        use windows_sys::Win32::Storage::FileSystem::{
            FILE_FLAG_BACKUP_SEMANTICS, FILE_FLAG_OPEN_REPARSE_POINT,
        };
        let file = File::options()
            .read(true)
            .custom_flags(FILE_FLAG_BACKUP_SEMANTICS | FILE_FLAG_OPEN_REPARSE_POINT)
            .open(&junction)
            .unwrap();
        let error = video::validate_opened_file(&file, &junction, true).unwrap_err();
        assert_eq!(error.to_string(), "Reparse point");
    }

    #[test]
    #[ignore = "Creating file symlinks requires Windows Developer Mode or SeCreateSymbolicLinkPrivilege"]
    fn rejects_file_symbolic_link() {
        let temp = tempfile::tempdir().unwrap();
        let root = safe_path(temp.path()).unwrap();
        let target = root.join("target.json");
        fs::write(&target, EXAMPLE).unwrap();
        std::os::windows::fs::symlink_file(target, root.join(NAME)).unwrap();
        assert_eq!(
            read(&root, &json!(NAME)).err(),
            Some("invalidCalibrationFile")
        );
    }
}
