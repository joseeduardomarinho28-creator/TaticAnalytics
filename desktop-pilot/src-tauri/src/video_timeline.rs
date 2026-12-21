//! Proves the relation between presentation time and decoded frame that the calibration sidecar does
//! not carry: in an MP4 or QuickTime file, frame `n` (1-based) must be presented at `(n - 1) / fps`,
//! without display rotation. Anything that cannot be proven, including other containers, is refused.

use std::io::{Read, Seek, SeekFrom};

const MAX_MOOV: u64 = 64 * 1024 * 1024;
const MAX_SAMPLES: usize = 1_000_000;
/// Largest distance, in frames, between a presentation time and its place on the frame grid.
const TOLERANCE: f64 = 0.25;

pub fn verify(file: &mut (impl Read + Seek), fps: f64, frame_count: usize) -> bool {
    moov(file)
        .and_then(|moov| check(&moov, fps, frame_count))
        .is_some()
}

fn moov(file: &mut (impl Read + Seek)) -> Option<Vec<u8>> {
    let length = file.seek(SeekFrom::End(0)).ok()?;
    let mut offset = 0u64;
    let mut found = None;
    for _ in 0..10_000 {
        if offset == length {
            return found;
        }
        file.seek(SeekFrom::Start(offset)).ok()?;
        let mut header = [0; 8];
        file.read_exact(&mut header).ok()?;
        let mut size = u64::from(be32(&header, 0)?);
        let mut start = 8;
        if size == 1 {
            let mut large = [0; 8];
            file.read_exact(&mut large).ok()?;
            size = u64::from_be_bytes(large);
            start = 16;
        } else if size == 0 {
            size = length - offset;
        }
        if size < start || size > length - offset {
            return None;
        }
        match &header[4..] {
            // Fragments keep their timing outside `moov`.
            b"moof" => return None,
            b"moov" => {
                if found.is_some() || size - start > MAX_MOOV {
                    return None;
                }
                let mut data = vec![0; (size - start) as usize];
                file.read_exact(&mut data).ok()?;
                found = Some(data);
            }
            _ => {}
        }
        offset += size;
    }
    None
}

fn be32(data: &[u8], at: usize) -> Option<u32> {
    Some(u32::from_be_bytes(data.get(at..at + 4)?.try_into().ok()?))
}

fn be64(data: &[u8], at: usize) -> Option<u64> {
    Some(u64::from_be_bytes(data.get(at..at + 8)?.try_into().ok()?))
}

/// Child boxes of a box payload, or None when the sizes are inconsistent.
fn children(mut data: &[u8]) -> Option<Vec<(&[u8], &[u8])>> {
    let mut boxes = Vec::new();
    while !data.is_empty() {
        let size = be32(data, 0)? as usize;
        if size < 8 || size > data.len() {
            return None;
        }
        boxes.push((&data[4..8], &data[8..size]));
        data = &data[size..];
    }
    Some(boxes)
}

fn child<'a>(data: &'a [u8], kind: &[u8]) -> Option<&'a [u8]> {
    children(data)?
        .into_iter()
        .find(|(name, _)| *name == kind)
        .map(|(_, payload)| payload)
}

/// `(count, value)` pairs of an `stts` or `ctts` table, expanded to one value per sample.
fn samples(table: &[u8]) -> Option<Vec<i64>> {
    let entries = be32(table, 4)? as usize;
    let mut values = Vec::new();
    for entry in 0..entries {
        let at = entry.checked_mul(8)?.checked_add(8)?;
        let count = be32(table, at)? as usize;
        if count > MAX_SAMPLES - values.len() {
            return None;
        }
        // Composition offsets are signed; sample durations never reach the sign bit.
        let value = i64::from(be32(table, at + 4)? as i32);
        values.resize(values.len() + count, value);
    }
    Some(values)
}

/// Media time where presentation starts. An empty or repeated edit would shift the frames.
fn edit_start(track: &[u8]) -> Option<i64> {
    let Some(list) = child(track, b"edts").and_then(|edits| child(edits, b"elst")) else {
        return Some(0);
    };
    if be32(list, 4)? != 1 {
        return None;
    }
    let (time, rate) = match list.first()? {
        0 => (i64::from(be32(list, 12)? as i32), be32(list, 16)?),
        1 => (be64(list, 16)? as i64, be32(list, 24)?),
        _ => return None,
    };
    (time >= 0 && rate == 0x0001_0000).then_some(time)
}

fn upright(header: &[u8]) -> Option<bool> {
    let at = match header.first()? {
        0 => 40,
        1 => 52,
        _ => return None,
    };
    // a, b, u, c, d, v of the display matrix: identity, translation ignored.
    let identity = [0x0001_0000, 0, 0, 0, 0x0001_0000, 0];
    for (index, expected) in identity.into_iter().enumerate() {
        if be32(header, at + index * 4)? != expected {
            return Some(false);
        }
    }
    Some(true)
}

fn check(moov: &[u8], fps: f64, frame_count: usize) -> Option<()> {
    if child(moov, b"mvex").is_some() || !(fps.is_finite() && fps > 0.0) {
        return None;
    }
    let tracks: Vec<_> = children(moov)?
        .into_iter()
        .filter(|(name, _)| *name == b"trak")
        .map(|(_, track)| track)
        .filter(|track| {
            child(track, b"mdia")
                .and_then(|media| child(media, b"hdlr"))
                .is_some_and(|handler| handler.get(8..12) == Some(b"vide"))
        })
        .collect();
    let [track] = tracks.as_slice() else {
        return None;
    };
    if !upright(child(track, b"tkhd")?)? {
        return None;
    }
    let media = child(track, b"mdia")?;
    let header = child(media, b"mdhd")?;
    let timescale = match header.first()? {
        0 => be32(header, 12)?,
        1 => be32(header, 20)?,
        _ => return None,
    };
    let table = child(child(media, b"minf")?, b"stbl")?;
    let durations = samples(child(table, b"stts")?)?;
    let offsets = match child(table, b"ctts") {
        Some(offsets) => samples(offsets)?,
        None => vec![0; durations.len()],
    };
    if timescale == 0 || durations.len() < frame_count || offsets.len() != durations.len() {
        return None;
    }
    let mut decode = 0i64;
    let mut times: Vec<i64> = durations
        .iter()
        .zip(offsets)
        .map(|(duration, offset)| {
            let time = decode + offset;
            decode += duration;
            time
        })
        .collect();
    times.sort_unstable();
    let start = edit_start(track)?;
    times
        .iter()
        .enumerate()
        .all(|(index, time)| {
            let frame = (time - start) as f64 / f64::from(timescale) * fps;
            (frame - index as f64).abs() < TOLERANCE
        })
        .then_some(())
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::io::Cursor;

    const IDENTITY: [u32; 9] = [0x1_0000, 0, 0, 0, 0x1_0000, 0, 0, 0, 0x4000_0000];

    fn atom(kind: &str, payload: impl AsRef<[u8]>) -> Vec<u8> {
        let payload = payload.as_ref();
        let mut data = (payload.len() as u32 + 8).to_be_bytes().to_vec();
        data.extend_from_slice(kind.as_bytes());
        data.extend_from_slice(payload);
        data
    }

    fn words(values: &[u32]) -> Vec<u8> {
        values.iter().flat_map(|v| v.to_be_bytes()).collect()
    }

    fn table(kind: &str, entries: &[(u32, u32)]) -> Vec<u8> {
        let mut values = vec![0, entries.len() as u32];
        values.extend(entries.iter().flat_map(|&(count, value)| [count, value]));
        atom(kind, words(&values))
    }

    /// A 25 fps video track with a timescale of 2500, so one frame lasts 100 units.
    struct Movie {
        matrix: [u32; 9],
        durations: Vec<(u32, u32)>,
        offsets: Vec<(u32, u32)>,
        edits: Vec<i32>,
        extra: Vec<u8>,
    }

    impl Default for Movie {
        fn default() -> Self {
            Movie {
                matrix: IDENTITY,
                durations: vec![(4, 100)],
                offsets: vec![],
                edits: vec![],
                extra: vec![],
            }
        }
    }

    impl Movie {
        fn bytes(&self) -> Vec<u8> {
            let mut header = words(&[0; 10]);
            header.extend(words(&self.matrix));
            let mut stbl = table("stts", &self.durations);
            if !self.offsets.is_empty() {
                stbl.extend(table("ctts", &self.offsets));
            }
            let mut handler = words(&[0, 0]);
            handler.extend_from_slice(b"vide");
            let media = [
                atom("mdhd", words(&[0, 0, 0, 2500, 400])),
                atom("hdlr", handler),
                atom("minf", atom("stbl", stbl)),
            ]
            .concat();
            let mut track = atom("tkhd", header);
            if !self.edits.is_empty() {
                let mut values = vec![0, self.edits.len() as u32];
                for &time in &self.edits {
                    values.extend([400, time as u32, 0x0001_0000]);
                }
                track.extend(atom("edts", atom("elst", words(&values))));
            }
            track.extend(atom("mdia", media));
            let mut moov = atom("trak", track);
            moov.extend(&self.extra);
            [atom("ftyp", b"isom"), atom("moov", moov)].concat()
        }

        fn verified(&self) -> bool {
            verify(&mut Cursor::new(self.bytes()), 25.0, 4)
        }
    }

    #[test]
    fn accepts_constant_rate_video_starting_at_zero() {
        assert!(Movie::default().verified());
        // B-frames: decode order differs and an edit list removes the initial composition delay.
        let reordered = Movie {
            offsets: vec![(1, 100), (1, 200), (1, 0), (1, 100)],
            edits: vec![100],
            ..Movie::default()
        };
        assert!(reordered.verified());
        // The last sample's duration does not move any presentation time.
        assert!(Movie {
            durations: vec![(3, 100), (1, 7)],
            ..Movie::default()
        }
        .verified());
    }

    #[test]
    fn refuses_shifted_variable_rotated_or_unprovable_timelines() {
        for movie in [
            // First frame presented at 0.04 s.
            Movie {
                offsets: vec![(4, 100)],
                ..Movie::default()
            },
            // An empty edit delays the start.
            Movie {
                edits: vec![-1, 0],
                ..Movie::default()
            },
            // An edit that drops the first frame.
            Movie {
                edits: vec![100],
                ..Movie::default()
            },
            // Variable frame rate.
            Movie {
                durations: vec![(2, 100), (1, 150), (1, 100)],
                ..Movie::default()
            },
            // Rotated by 90 degrees.
            Movie {
                matrix: [0, 0x1_0000, 0, 0xFFFF_0000, 0, 0, 0, 0, 0x4000_0000],
                ..Movie::default()
            },
            // Fewer samples than the calibrated frames.
            Movie {
                durations: vec![(3, 100)],
                ..Movie::default()
            },
            // Fragmented movie.
            Movie {
                extra: atom("mvex", []),
                ..Movie::default()
            },
        ] {
            assert!(!movie.verified());
        }
        let good = Movie::default().bytes();
        assert!(!verify(&mut Cursor::new(&good), 30.0, 4));
        assert!(!verify(&mut Cursor::new(&good[..good.len() - 3]), 25.0, 4));
        assert!(!verify(&mut Cursor::new(b"\x1a\x45\xdf\xa3 webm"), 25.0, 4));
        assert!(!verify(&mut Cursor::new(b""), 25.0, 4));
    }
}
