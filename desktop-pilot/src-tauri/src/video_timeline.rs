//! Extracts the presentation timestamps of a single untransformed MP4/QuickTime video track.
//! The pipeline numbers decoded pictures in presentation order. Only edits that preserve every
//! picture in that order are supported. Fragmented and ambiguous timelines are refused.

use std::{
    cell::Cell,
    io::{Read, Seek, SeekFrom},
};

const MAX_MOOV: u64 = 64 * 1024 * 1024;
const MAX_SAMPLES: usize = 1_000_000;
/// Boxes looked at inside `moov`; a real movie has a few dozen on the paths read here.
const MAX_BOXES: usize = 10_000;
/// The identity display matrix of `mvhd` and `tkhd`: 16.16 values, with a 2.30 last column.
const IDENTITY: [u32; 9] = [0x1_0000, 0, 0, 0, 0x1_0000, 0, 0, 0, 0x4000_0000];

pub fn presentation_times(file: &mut (impl Read + Seek), frame_count: usize) -> Option<Vec<f64>> {
    check(&moov(file)?, frame_count)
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

type Atom<'a> = (&'a [u8], &'a [u8]);

/// The child boxes of a payload, one at a time. An inconsistent size or an exhausted budget yields
/// one `None` and ends the walk.
fn children<'a>(
    mut data: &'a [u8],
    budget: &'a Cell<usize>,
) -> impl Iterator<Item = Option<Atom<'a>>> {
    std::iter::from_fn(move || {
        if data.is_empty() {
            return None;
        }
        let item = (|| {
            budget.set(budget.get().checked_sub(1)?);
            let size = be32(data, 0)? as usize;
            if size < 8 || size > data.len() {
                return None;
            }
            let atom = (&data[4..8], &data[8..size]);
            data = &data[size..];
            Some(atom)
        })();
        if item.is_none() {
            data = &[];
        }
        Some(item)
    })
}

/// The payload of each wanted child. None when the parent is malformed or one appears twice.
fn find<'a, const N: usize>(
    data: &'a [u8],
    wanted: [&[u8; 4]; N],
    budget: &'a Cell<usize>,
) -> Option<[Option<&'a [u8]>; N]> {
    let mut found = [None; N];
    for atom in children(data, budget) {
        let (name, payload) = atom?;
        if let Some(index) = wanted.iter().position(|kind| name == *kind) {
            if found[index].replace(payload).is_some() {
                return None;
            }
        }
    }
    Some(found)
}

/// The fixed-width entries of a full box, whose length must agree with its entry count.
fn entries(table: &[u8], width: usize) -> Option<std::slice::ChunksExact<'_, u8>> {
    let count = be32(table, 4)? as usize;
    let body = table.get(8..)?;
    (body.len() == count.checked_mul(width)?).then(|| body.chunks_exact(width))
}

/// An `stts` or `ctts` table expanded to one value per sample.
fn samples(table: &[u8], value: impl Fn(u32) -> Option<i64>) -> Option<Vec<i64>> {
    let mut values = Vec::new();
    for entry in entries(table, 8)? {
        let count = be32(entry, 0)? as usize;
        if count == 0 || count > MAX_SAMPLES - values.len() {
            return None;
        }
        values.resize(values.len() + count, value(be32(entry, 4)?)?);
    }
    Some(values)
}

/// A single normal-speed media edit, optionally preceded by an empty edit.
fn edit(list: &[u8]) -> Option<(u64, u64, i64)> {
    let version = *list.first()?;
    let width = match version {
        0 => 12,
        1 => 20,
        _ => return None,
    };
    let mut list = entries(list, width)?;
    let read = |entry: &[u8]| {
        let (duration, time, rate) = if version == 0 {
            (
                u64::from(be32(entry, 0)?),
                i64::from(be32(entry, 4)? as i32),
                be32(entry, 8)?,
            )
        } else {
            (be64(entry, 0)?, be64(entry, 8)? as i64, be32(entry, 16)?)
        };
        (duration > 0 && rate == 0x0001_0000).then_some((duration, time))
    };
    let (mut segment, mut start) = read(list.next()?)?;
    let mut delay = 0;
    if start == -1 {
        delay = segment;
        (segment, start) = read(list.next()?)?;
    }
    (list.next().is_none() && start >= 0).then_some((delay, segment, start))
}

/// Timescale of an `mvhd` or `mdhd` box.
fn timescale(header: &[u8]) -> Option<u32> {
    let scale = match header.first()? {
        0 => be32(header, 12)?,
        1 => be32(header, 20)?,
        _ => return None,
    };
    (scale > 0).then_some(scale)
}

/// Whether the display matrix at the version-dependent offset leaves the picture untouched.
fn untransformed(header: &[u8], version_0: usize, version_1: usize) -> Option<bool> {
    let at = match header.first()? {
        0 => version_0,
        1 => version_1,
        _ => return None,
    };
    for (index, expected) in IDENTITY.into_iter().enumerate() {
        if be32(header, at + index * 4)? != expected {
            return Some(false);
        }
    }
    Some(true)
}

fn check(moov: &[u8], frame_count: usize) -> Option<Vec<f64>> {
    if !(1..=MAX_SAMPLES).contains(&frame_count) {
        return None;
    }
    let budget = Cell::new(MAX_BOXES);
    let mut movie = None;
    let mut video = None;
    for atom in children(moov, &budget) {
        match atom? {
            (b"mvhd", header) if movie.replace(header).is_some() => return None,
            (b"mvex", _) => return None,
            (b"trak", track) => {
                let [header, media, edits] = find(track, [b"tkhd", b"mdia", b"edts"], &budget)?;
                let [handler, media_header, information] =
                    find(media?, [b"hdlr", b"mdhd", b"minf"], &budget)?;
                if handler?.get(8..12)? == b"vide"
                    && video
                        .replace((header?, media_header?, information?, edits))
                        .is_some()
                {
                    return None;
                }
            }
            _ => {}
        }
    }
    let movie = movie?;
    let (header, media_header, information, edits) = video?;
    if !untransformed(movie, 36, 48)? || !untransformed(header, 40, 52)? {
        return None;
    }
    let [table] = find(information, [b"stbl"], &budget)?;
    let [durations, offsets] = find(table?, [b"stts", b"ctts"], &budget)?;
    // Durations are unsigned; composition offsets are signed only in version 1.
    let durations = durations?;
    if *durations.first()? != 0 {
        return None;
    }
    let durations = samples(durations, |value| (value > 0).then_some(i64::from(value)))?;
    let offsets = match offsets {
        Some(table) => match table.first()? {
            0 => samples(table, |value| Some(i64::from(value)))?,
            1 => samples(table, |value| Some(i64::from(value as i32)))?,
            _ => return None,
        },
        None => vec![0; durations.len()],
    };
    if durations.len() != frame_count || offsets.len() != durations.len() {
        return None;
    }
    let mut decode = 0i64;
    let mut times = Vec::with_capacity(durations.len());
    for (duration, offset) in durations.into_iter().zip(offsets) {
        times.push(decode.checked_add(offset)?);
        decode = decode.checked_add(duration)?;
    }
    times.sort_unstable();
    let movie_scale = timescale(movie)?;
    let media_scale = timescale(media_header)?;
    // Check the two-microsecond boundary in ticks before adding the edit delay or rounding.
    if times.windows(2).any(|pair| {
        (i128::from(pair[1]) - i128::from(pair[0])) * 1_000_000 <= 2 * i128::from(media_scale)
    }) {
        return None;
    }
    let (delay, segment, start) = match edits {
        None => (0, None, 0),
        Some(edits) => {
            let [list] = find(edits, [b"elst"], &budget)?;
            let (delay, segment, start) = edit(list?)?;
            (delay, Some(segment), start)
        }
    };
    // In the supported edit shape, the media edit starts exactly on the first picture.
    // This excludes leading gaps inside the media edit that players can interpret differently.
    if *times.first()? < start || (segment.is_some() && *times.first()? != start) {
        return None;
    }
    let end = times.last()?.checked_sub(start)?;
    let out_of_bounds = match segment {
        Some(length) => {
            i128::from(end) * i128::from(movie_scale)
                >= i128::from(length) * i128::from(media_scale)
        }
        None => times.last()?.checked_sub(*times.first()?)? > decode,
    };
    if out_of_bounds {
        return None;
    }
    let delay = delay as f64 / f64::from(movie_scale);
    let times: Vec<_> = times
        .into_iter()
        .map(|time| (time - start) as f64 / f64::from(media_scale) + delay)
        .collect();
    // Leave room for the browser's microsecond timestamp rounding without ambiguous lookups.
    times
        .windows(2)
        .all(|pair| pair[1] - pair[0] > 0.000002)
        .then_some(times)
}

#[cfg(test)]
pub(crate) mod tests {
    use super::*;
    use std::io::Cursor;

    fn atom(kind: &str, payload: impl AsRef<[u8]>) -> Vec<u8> {
        let payload = payload.as_ref();
        let mut data = (payload.len() as u32 + 8).to_be_bytes().to_vec();
        data.extend_from_slice(kind.as_bytes());
        data.extend_from_slice(payload);
        data
    }

    /// The same box with a 64-bit size.
    fn extended(kind: &str, payload: &[u8]) -> Vec<u8> {
        let mut data = 1u32.to_be_bytes().to_vec();
        data.extend_from_slice(kind.as_bytes());
        data.extend_from_slice(&(payload.len() as u64 + 16).to_be_bytes());
        data.extend_from_slice(payload);
        data
    }

    fn words(values: &[u32]) -> Vec<u8> {
        values.iter().flat_map(|v| v.to_be_bytes()).collect()
    }

    fn table(kind: &str, version: u32, entries: &[(u32, u32)]) -> Vec<u8> {
        let mut values = vec![version << 24, entries.len() as u32];
        values.extend(entries.iter().flat_map(|&(count, value)| [count, value]));
        atom(kind, words(&values))
    }

    fn edts(entries: &[(u32, i32)]) -> Vec<u8> {
        let mut values = vec![0, entries.len() as u32];
        for &(segment, time) in entries {
            values.extend([segment, time as u32, 0x0001_0000]);
        }
        atom("edts", atom("elst", words(&values)))
    }

    /// Four frames at 25 fps: media timescale 2500 (100 per frame), movie timescale 1000.
    struct Movie {
        movie_matrix: [u32; 9],
        matrix: [u32; 9],
        media_scale: u32,
        durations: Vec<(u32, u32)>,
        offsets: (u32, Vec<(u32, u32)>),
        edits: Vec<u8>,
        extra: Vec<u8>,
    }

    impl Default for Movie {
        fn default() -> Self {
            Movie {
                movie_matrix: IDENTITY,
                matrix: IDENTITY,
                media_scale: 2500,
                durations: vec![(4, 100)],
                offsets: (0, vec![]),
                edits: vec![],
                extra: vec![],
            }
        }
    }

    impl Movie {
        fn moov(&self) -> Vec<u8> {
            let mut movie = words(&[0, 0, 0, 1000, 160, 0x1_0000, 0x0100_0000, 0, 0]);
            movie.extend(words(&self.movie_matrix));
            let mut header = words(&[0; 10]);
            header.extend(words(&self.matrix));
            let mut stbl = table("stts", 0, &self.durations);
            if !self.offsets.1.is_empty() {
                stbl.extend(table("ctts", self.offsets.0, &self.offsets.1));
            }
            let mut handler = words(&[0, 0]);
            handler.extend_from_slice(b"vide");
            let media = [
                atom("mdhd", words(&[0, 0, 0, self.media_scale, 400])),
                atom("hdlr", handler),
                atom("minf", atom("stbl", stbl)),
            ]
            .concat();
            let mut track = atom("tkhd", header);
            track.extend(&self.edits);
            track.extend(atom("mdia", media));
            [atom("mvhd", movie), atom("trak", track), self.extra.clone()].concat()
        }

        fn file(&self) -> Vec<u8> {
            [atom("ftyp", b"isom"), atom("moov", self.moov())].concat()
        }

        fn verified(&self) -> bool {
            accepts(&self.file())
        }
    }

    pub(crate) fn four_frame_fixture() -> Vec<u8> {
        Movie::default().file()
    }

    fn accepts(file: &[u8]) -> bool {
        presentation_times(&mut Cursor::new(file), 4).is_some()
    }

    #[test]
    fn accepts_constant_rate_video_starting_at_zero() {
        assert!(Movie::default().verified());
        // B-frames: decode order differs and an edit list removes the initial composition delay.
        for offsets in [
            (0, vec![(1, 100), (1, 200), (1, 0), (1, 100)]),
            (1, vec![(1, 100), (1, 200), (1, 0), (1, 100)]),
        ] {
            assert!(Movie {
                offsets,
                edits: edts(&[(160, 100)]),
                ..Movie::default()
            }
            .verified());
        }
        // Version 1 composition offsets are signed.
        assert!(Movie {
            offsets: (1, vec![(1, 0), (1, 100), (1, -100i32 as u32), (1, 0)]),
            ..Movie::default()
        }
        .verified());
    }

    #[test]
    fn maps_shifted_variable_presentation_order() {
        let movie = Movie {
            durations: vec![(2, 100), (1, 150), (1, 100)],
            offsets: (0, vec![(1, 100), (1, 200), (1, 0), (1, 75)]),
            edits: edts(&[(40, -1), (180, 100)]),
            ..Movie::default()
        };
        let times = check(&movie.moov(), 4).unwrap();
        for (actual, expected) in times.into_iter().zip([0.04, 0.08, 0.12, 0.17]) {
            assert!((actual - expected).abs() < 1e-9);
        }
    }

    #[test]
    fn refuses_duplicate_presentation_times() {
        let movie = Movie {
            offsets: (0, vec![(1, 100), (3, 0)]),
            ..Movie::default()
        };
        assert!(!movie.verified());
    }

    #[test]
    fn requires_more_than_two_microseconds_between_presentation_times() {
        for delay in [0, 80] {
            for (interval, accepted) in [(1, false), (2, false), (3, true)] {
                let movie = Movie {
                    media_scale: 1_000_000,
                    durations: vec![(1, interval), (3, 40_000)],
                    edits: if delay == 0 {
                        edts(&[(160, 0)])
                    } else {
                        edts(&[(delay, -1), (160, 0)])
                    },
                    ..Movie::default()
                };
                assert_eq!(
                    movie.verified(),
                    accepted,
                    "interval: {interval} µs, start delay: {delay} ms"
                );
            }
        }
    }

    #[test]
    fn refuses_multiple_media_edits_and_non_unit_playback_rates() {
        let segmented = Movie {
            edits: edts(&[(80, 0), (80, 200)]),
            ..Movie::default()
        };
        assert!(!segmented.verified());

        for rate in [0, 0x0000_8000, 0x0002_0000] {
            let movie = Movie {
                edits: atom("edts", atom("elst", words(&[0, 1, 160, 0, rate]))),
                ..Movie::default()
            };
            assert!(!movie.verified(), "rate: {rate:#x}");
        }
    }

    #[test]
    fn refuses_transformed_or_unprovable_timelines() {
        let rotated = [0, 0x1_0000, 0, 0xFFFF_0000, 0, 0, 0, 0, 0x4000_0000];
        let mut moved = IDENTITY;
        moved[6] = 0x1_0000;
        for movie in [
            // An edit that drops the first frame, and one that ends before the last.
            Movie {
                edits: edts(&[(160, 100)]),
                ..Movie::default()
            },
            Movie {
                edits: edts(&[(120, 0)]),
                ..Movie::default()
            },
            // An edit box without a readable list is not the same as no edit.
            Movie {
                edits: atom("edts", []),
                ..Movie::default()
            },
            Movie {
                edits: atom("edts", atom("elst", words(&[0, 2, 160, 0, 0x1_0000]))),
                ..Movie::default()
            },
            // Version 1 edit starting at the largest media time.
            Movie {
                edits: atom(
                    "edts",
                    atom(
                        "elst",
                        words(&[0x0100_0000, 1, 0, 160, 0x7FFF_FFFF, u32::MAX, 0x1_0000]),
                    ),
                ),
                ..Movie::default()
            },
            Movie {
                durations: vec![(3, 100), (1, 0)],
                ..Movie::default()
            },
            Movie {
                durations: vec![(3, 100), (1, u32::MAX), (1, 100)],
                ..Movie::default()
            },
            // A version 0 offset is unsigned, so this one is far in the future.
            Movie {
                offsets: (0, vec![(3, 0), (1, -100i32 as u32)]),
                ..Movie::default()
            },
            Movie {
                offsets: (2, vec![(4, 0)]),
                ..Movie::default()
            },
            // Empty entries, oversized counts and too few samples.
            Movie {
                durations: vec![(0, 100), (4, 100)],
                ..Movie::default()
            },
            Movie {
                durations: vec![(u32::MAX, 100)],
                ..Movie::default()
            },
            Movie {
                durations: vec![(3, 100)],
                ..Movie::default()
            },
            // Rotation on the track or on the whole movie, and a translation.
            Movie {
                matrix: rotated,
                ..Movie::default()
            },
            Movie {
                movie_matrix: rotated,
                ..Movie::default()
            },
            Movie {
                matrix: moved,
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
        let good = [atom("ftyp", b"isom"), atom("moov", Movie::default().moov())].concat();
        assert!(presentation_times(&mut Cursor::new(&good), 3).is_none());
        assert!(!accepts(&good[..good.len() - 3]));
        assert!(!accepts(b"\x1a\x45\xdf\xa3 webm"));
        assert!(!accepts(b""));
    }

    #[test]
    fn bounds_the_boxes_walked_and_the_sizes_understood() {
        let moov = Movie::default().moov();
        // 64-bit and open-ended sizes are understood at the top level only.
        assert!(accepts(&extended("moov", &moov)));
        let mut open_ended = atom("moov", &moov);
        open_ended[..4].fill(0);
        assert!(accepts(&open_ended));
        assert!(!Movie {
            extra: extended("free", &[]),
            ..Movie::default()
        }
        .verified());
        assert!(Movie {
            extra: atom("free", []).repeat(100),
            ..Movie::default()
        }
        .verified());
        assert!(!Movie {
            extra: atom("free", []).repeat(MAX_BOXES),
            ..Movie::default()
        }
        .verified());
    }
}
