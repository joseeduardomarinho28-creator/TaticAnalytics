use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use sha2::{Digest, Sha256};
use std::{
    fs::File,
    io::{self, BufReader, Read},
    path::Path,
};
use tauri::{AppHandle, Manager};

use crate::{
    inbox::{plain_file, run_path, safe_path},
    video,
};

pub const NAME: &str = "calibration.json";
const MAX_BYTES: u64 = 64 * 1024 * 1024;
const MAX_FRAMES: usize = 1_000_000;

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
    for i in 0..3 {
        for j in 0..3 {
            gram[i][j] = matrix.iter().map(|row| row[i] * row[j]).sum();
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
    for i in 0..3 {
        for j in 0..3 {
            let (r, s) = ((j + 1) % 3, (j + 2) % 3);
            let (t, u) = ((i + 1) % 3, (i + 2) % 3);
            adj[i][j] = a[r][t] * a[s][u] - a[r][u] * a[s][t];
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
    let mut bytes = Vec::new();
    file.take(MAX_BYTES + 1)
        .read_to_end(&mut bytes)
        .map_err(|_| "invalidCalibrationFile")?;
    if bytes.len() as u64 > MAX_BYTES {
        return Err("calibrationTooLarge");
    }
    check_structure(&bytes)?;
    serde_json::from_slice(&bytes).map_err(|_| "invalidCalibration")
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
    let mut hash = Sha256::new();
    io::copy(&mut file, &mut hash).map_err(|_| "videoUnavailable")?;
    Ok(format!("{:x}", hash.finalize()))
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
        run_path(&entry, &format!("calibration-{hash}")).map_err(|_| "calibrationStorageFailed")?;
    let mut temp =
        tempfile::NamedTempFile::new_in(&directory).map_err(|_| "calibrationStorageFailed")?;
    serde_json::to_writer(temp.as_file_mut(), calibration)
        .map_err(|_| "calibrationStorageFailed")?;
    temp.as_file()
        .sync_all()
        .map_err(|_| "calibrationStorageFailed")?;
    temp.persist(directory.join(NAME))
        .map_err(|_| "calibrationStorageFailed")?;
    Ok(())
}

fn load(app: &AppHandle, id: &str, entry: &Value) -> Result<Calibration, &'static str> {
    let hash = entry["trackingSha256"]
        .as_str()
        .filter(|hash| valid_hash(hash))
        .ok_or("frameMismatch")?;
    let directory = entry_dir(app, id)?;
    let (calibration, tracking) = read_revision(&directory, hash)?;
    let linked = video::open_linked_original(app, id).map_err(|_| "videoUnavailable")?;
    let hash = linked.map(video_hash).transpose()?;
    let source = &entry["sourceVideo"];
    validate(
        &calibration,
        &tracking,
        hash.as_deref()
            .or_else(|| full_fingerprint(&source["fileSizeBytes"], &source["fingerprintSha256"])),
    )?;
    Ok(calibration)
}

fn read_revision(directory: &Path, hash: &str) -> Result<(Calibration, Tracking), &'static str> {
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
    let mut digest = Sha256::new();
    let mut limited = (&mut file).take(crate::inbox::TRACKING_MAX + 1);
    let mut reader = BufReader::new(HashReader {
        source: &mut limited,
        digest: &mut digest,
    });
    let tracking = serde_json::from_reader(&mut reader).map_err(|_| "frameMismatch")?;
    if limited.limit() == 0 || format!("{:x}", digest.finalize()) != hash {
        return Err("frameMismatch");
    }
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

pub fn library_response(app: &AppHandle, id: &str, entry: &Value) -> Value {
    match load(app, id, entry) {
        Ok(calibration) => json!({ "status": "available", "calibration": calibration }),
        Err(reason) => json!({ "status": "disabled", "reason": reason }),
    }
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
        fs::create_dir(&folder).unwrap();
        let sidecar = folder.join(NAME);
        fs::write(&sidecar, EXAMPLE).unwrap();
        let (data, tracking) = read_revision(&entry, &hash).unwrap();
        assert_eq!(validate(&data, &tracking, None), Ok(()));
        fs::write(&sidecar, EXAMPLE.replace("0.01", "0.3")).unwrap();
        let (data, tracking) = read_revision(&entry, &hash).unwrap();
        assert_eq!(validate(&data, &tracking, None), Err("invalidCalibration"));
        fs::write(tracking_file, [bytes.as_slice(), b" "].concat()).unwrap();
        assert_eq!(read_revision(&entry, &hash).err(), Some("frameMismatch"));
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
            EXAMPLE.replace("0.01", &format!("{}0{}", "[".repeat(17), "]".repeat(17))),
            EXAMPLE.replace(", \"matrix_undistorted_pixel_to_metre\": null", ""),
            EXAMPLE.replace("0.01", &format!("\"{}\"", "a".repeat(4097))),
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
        let result = Command::new("cmd")
            .args(["/d", "/c", "mklink", "/J"])
            .arg(&junction)
            .arg(&target)
            .output()
            .unwrap();
        assert!(result.status.success());
        assert_eq!(
            read(&root.join("junction"), &json!(NAME)).err(),
            Some("invalidCalibrationFile")
        );

        let linked = root.join(NAME);
        if std::os::windows::fs::symlink_file(target.join(NAME), linked).is_ok() {
            assert_eq!(
                read(&root, &json!(NAME)).err(),
                Some("invalidCalibrationFile")
            );
        }
    }
}
