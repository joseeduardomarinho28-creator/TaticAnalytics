package com.taticanalytics.service;

import com.fasterxml.jackson.databind.DeserializationFeature;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.fasterxml.jackson.databind.SerializationFeature;
import com.fasterxml.jackson.datatype.jsr310.JavaTimeModule;
import com.taticanalytics.io.JsonFrameParser;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Service;

import java.io.IOException;
import java.io.InputStream;
import java.nio.channels.FileChannel;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.attribute.BasicFileAttributes;
import java.security.DigestInputStream;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.time.Instant;
import java.util.ArrayList;
import java.util.Comparator;
import java.util.HexFormat;
import java.util.List;
import java.util.Optional;
import java.util.UUID;
import java.util.regex.Pattern;

import static java.nio.file.LinkOption.NOFOLLOW_LINKS;
import static java.nio.file.StandardCopyOption.ATOMIC_MOVE;
import static java.nio.file.StandardCopyOption.REPLACE_EXISTING;
import static java.nio.file.StandardOpenOption.CREATE;
import static java.nio.file.StandardOpenOption.WRITE;

@Service
public class FileMatchLibrary implements MatchLibrary {
    private static final String TRACKING = "tracking.json";
    private static final String COLORS = "team-colors.json";
    private static final String METADATA = "metadata.json";
    private static final Pattern ID = Pattern.compile("[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}");
    private static final Pattern SHA256 = Pattern.compile("[0-9a-f]{64}");
    // File locks coordinate processes. The monitor prevents overlapping locks within this JVM.
    private static final Object JVM_LOCK = new Object();

    private final Path root;
    private final JsonFrameParser parser;
    private final ObjectMapper mapper = new ObjectMapper()
            .registerModule(new JavaTimeModule())
            .disable(SerializationFeature.WRITE_DATES_AS_TIMESTAMPS)
            .enable(DeserializationFeature.FAIL_ON_TRAILING_TOKENS);

    public FileMatchLibrary(@Value("${taticanalytics.library.directory:${user.home}/.taticanalytics/library}") Path root,
                            JsonFrameParser parser) {
        this.root = root.toAbsolutePath().normalize();
        this.parser = parser;
    }

    private record StoredEntry(Metadata metadata, String sha256, long size, Instant savedAt, SourceVideo sourceVideo,
                               UUID revision, List<String> supersededHashes) {
        StoredEntry {
            supersededHashes = supersededHashes == null ? List.of() : List.copyOf(supersededHashes);
        }

        StoredEntry withMetadata(Metadata value) {
            return new StoredEntry(value, sha256, size, savedAt, sourceVideo, revision, supersededHashes);
        }

        Path tracking(Path folder) {
            return folder.resolve(revision == null ? TRACKING : revision + ".json");
        }

        Entry toEntry(String id) {
            return new Entry(id, metadata, savedAt, sha256, sourceVideo, supersededHashes);
        }
    }

    @Override
    public SaveResult save(InputStream tracking, Metadata metadata, SourceVideo sourceVideo, String expectedHash,
                           String replaceId, String replaceHash) throws IOException {
        return locked(() -> {
            Path staged = Files.createTempDirectory(root, ".save-");
            try {
                Path file = staged.resolve(TRACKING);
                MessageDigest digest = sha256();
                long size = Files.copy(new DigestInputStream(tracking, digest), file);
                String hash = HexFormat.of().formatHex(digest.digest());
                if (expectedHash != null && !expectedHash.equals(hash)) {
                    throw new IllegalArgumentException("Tracking checksum changed");
                }
                try (InputStream saved = Files.newInputStream(file)) {
                    parser.validateUpload(saved);
                }
                for (Entry entry : readEntries()) {
                    Path existing = root.resolve(entry.id());
                    Optional<StoredEntry> stored = readEntry(existing);
                    if (stored.isPresent() && (stored.get().supersededHashes().contains(hash)
                            || (stored.get().sha256().equals(hash)
                            && Files.mismatch(file, stored.get().tracking(existing)) == -1))) {
                        return new SaveResult(entry, false);
                    }
                }
                if (replaceId != null) {
                    StoredEntry current = find(replaceId)
                            .filter(entry -> entry.sha256().equals(replaceHash))
                            .orElseThrow(() -> new IllegalArgumentException("Replacement entry changed"));
                    Path folder = root.resolve(replaceId);
                    List<String> history = new ArrayList<>(current.supersededHashes());
                    history.add(current.sha256());
                    StoredEntry updated = new StoredEntry(current.metadata(), hash, size, current.savedAt(),
                            sourceVideo, UUID.randomUUID(), history);
                    Path revision = updated.tracking(folder);
                    Files.move(file, revision, ATOMIC_MOVE);
                    boolean published = false;
                    try {
                        mapper.writeValue(staged.resolve(METADATA).toFile(), updated.withMetadata(withoutColors(updated.metadata())));
                        Files.move(staged.resolve(METADATA), folder.resolve(METADATA), ATOMIC_MOVE, REPLACE_EXISTING);
                        published = true;
                    } finally {
                        if (!published) {
                            Files.deleteIfExists(revision);
                        }
                    }
                    // Once the pointer changes, failure to clean an old revision cannot undo the save.
                    try {
                        Files.deleteIfExists(current.tracking(folder));
                    } catch (IOException ignored) {
                        // Deleting the library entry also removes any superseded revision.
                    }
                    return new SaveResult(updated.toEntry(replaceId), false, true);
                }
                String id = UUID.randomUUID().toString();
                StoredEntry stored = new StoredEntry(metadata, hash, size, Instant.now(), sourceVideo, null, List.of());
                mapper.writeValue(staged.resolve(METADATA).toFile(), stored.withMetadata(withoutColors(metadata)));
                if (hasColors(metadata)) {
                    mapper.writeValue(staged.resolve(COLORS).toFile(), new ColorSnapshots(null, metadata));
                }
                Files.move(staged, root.resolve(id), ATOMIC_MOVE);
                return new SaveResult(stored.toEntry(id), true);
            } finally {
                removeFiles(staged);
            }
        });
    }

    @Override
    public List<Entry> list() throws IOException {
        return locked(this::readEntries);
    }

    @Override
    public Optional<Entry> edit(String id, Metadata metadata) throws IOException {
        return locked(() -> {
            Optional<StoredEntry> current = find(id);
            if (current.isEmpty()) {
                return Optional.empty();
            }
            Path folder = root.resolve(id);
            if (withoutColors(current.get().metadata()).equals(withoutColors(metadata))) {
                if (!current.get().metadata().equals(metadata)) {
                    writeColors(folder, new ColorSnapshots(null, metadata));
                }
                return Optional.of(current.get().withMetadata(metadata).toEntry(id));
            }
            Path staged = Files.createTempFile(folder, ".metadata-", ".tmp");
            StoredEntry updated = new StoredEntry(metadata, current.get().sha256(), current.get().size(),
                    current.get().savedAt(), current.get().sourceVideo(), current.get().revision(), current.get().supersededHashes());
            try {
                mapper.writeValue(staged.toFile(), updated.withMetadata(withoutColors(metadata)));
                if (hasColors(current.get().metadata()) || hasColors(metadata)
                        || Files.exists(folder.resolve(COLORS), NOFOLLOW_LINKS)) {
                    // Both snapshots keep colors available on either side of the metadata commit.
                    writeColors(folder, new ColorSnapshots(current.get().metadata(), metadata));
                }
                Files.move(staged, folder.resolve(METADATA), ATOMIC_MOVE, REPLACE_EXISTING);
                return Optional.of(updated.toEntry(id));
            } finally {
                Files.deleteIfExists(staged);
            }
        });
    }

    @Override
    public boolean delete(String id) throws IOException {
        return locked(() -> {
            if (!isValidId(id) || !isPlainDirectory(root.resolve(id))) {
                return false;
            }
            Path removed = root.resolve(".delete-" + UUID.randomUUID());
            Files.move(root.resolve(id), removed, ATOMIC_MOVE);
            removeFiles(removed);
            return true;
        });
    }

    @Override
    public <T> Optional<T> readTracking(String id, TrackingReader<T> reader) throws IOException {
        return locked(() -> {
            Optional<StoredEntry> current = find(id);
            if (current.isEmpty()) {
                return Optional.empty();
            }
            try (InputStream input = Files.newInputStream(current.get().tracking(root.resolve(id)), NOFOLLOW_LINKS)) {
                return Optional.of(reader.read(input));
            }
        });
    }

    private Optional<StoredEntry> find(String id) {
        return isValidId(id) ? readEntry(root.resolve(id)) : Optional.empty();
    }

    private static boolean isValidId(String id) {
        return id != null && ID.matcher(id).matches();
    }

    private List<Entry> readEntries() throws IOException {
        List<Entry> entries = new ArrayList<>();
        try (var folders = Files.newDirectoryStream(root, path -> ID.matcher(path.getFileName().toString()).matches())) {
            for (Path folder : folders) {
                readEntry(folder).ifPresent(stored -> entries.add(stored.toEntry(folder.getFileName().toString())));
            }
        }
        entries.sort(Comparator.comparing(Entry::id));
        return entries;
    }

    private Optional<StoredEntry> readEntry(Path folder) {
        Path metadata = folder.resolve(METADATA);
        if (!isPlainDirectory(folder)
                || !Files.isRegularFile(metadata, NOFOLLOW_LINKS)) {
            return Optional.empty();
        }
        try (InputStream input = Files.newInputStream(metadata, NOFOLLOW_LINKS)) {
            if (Files.size(metadata) > 1024 * 1024) {
                return Optional.empty();
            }
            StoredEntry stored = mapper.readValue(input, StoredEntry.class);
            if (stored == null || stored.metadata() == null || stored.sha256() == null
                    || !SHA256.matcher(stored.sha256()).matches() || stored.size() <= 0
                    || !Files.isRegularFile(stored.tracking(folder), NOFOLLOW_LINKS)
                    || stored.size() != Files.size(stored.tracking(folder))) {
                return Optional.empty();
            }
            return Optional.of(stored.withMetadata(readColors(folder, stored.metadata())));
        } catch (IOException ex) {
            return Optional.empty();
        }
    }

    private record ColorSnapshots(Metadata previous, Metadata next) {}

    private static boolean hasColors(Metadata metadata) {
        return metadata.homeTeamColor() != null || metadata.awayTeamColor() != null;
    }

    private static Metadata withoutColors(Metadata metadata) {
        return new Metadata(metadata.homeTeam(), metadata.awayTeam(), metadata.competition(), metadata.homeTeamId());
    }

    private void writeColors(Path folder, ColorSnapshots snapshots) throws IOException {
        Path staged = Files.createTempFile(folder, ".colors-", ".tmp");
        try {
            mapper.writeValue(staged.toFile(), snapshots);
            Files.move(staged, folder.resolve(COLORS), ATOMIC_MOVE, REPLACE_EXISTING);
        } finally {
            Files.deleteIfExists(staged);
        }
    }

    private Metadata readColors(Path folder, Metadata metadata) {
        Path colors = folder.resolve(COLORS);
        if (!Files.isRegularFile(colors, NOFOLLOW_LINKS)) {
            return metadata;
        }
        try (InputStream input = Files.newInputStream(colors, NOFOLLOW_LINKS)) {
            if (Files.size(colors) > 8192) {
                return metadata;
            }
            ColorSnapshots snapshots = mapper.readValue(input, ColorSnapshots.class);
            if (snapshots != null) {
                if (snapshots.next() != null && withoutColors(snapshots.next()).equals(metadata)) {
                    return snapshots.next();
                }
                if (snapshots.previous() != null && withoutColors(snapshots.previous()).equals(metadata)) {
                    return snapshots.previous();
                }
            }
        } catch (IOException ignored) {
            // The match still opens when the optional color data is unreadable.
        }
        return metadata;
    }

    private static void removeFiles(Path folder) throws IOException {
        if (isPlainDirectory(folder)) {
            try (var files = Files.newDirectoryStream(folder)) {
                for (Path file : files) {
                    removeFiles(file);
                }
            }
        }
        Files.deleteIfExists(folder);
    }

    private static boolean isPlainDirectory(Path path) {
        try {
            BasicFileAttributes attributes = Files.readAttributes(path, BasicFileAttributes.class, NOFOLLOW_LINKS);
            // Windows junctions can report as both directories and reparse points.
            return attributes.isDirectory() && !attributes.isOther();
        } catch (IOException ex) {
            return false;
        }
    }

    private static MessageDigest sha256() {
        try {
            return MessageDigest.getInstance("SHA-256");
        } catch (NoSuchAlgorithmException ex) {
            throw new IllegalStateException("SHA-256 unavailable", ex);
        }
    }

    private <T> T locked(IoAction<T> action) throws IOException {
        synchronized (JVM_LOCK) {
            Files.createDirectories(root);
            try (var channel = FileChannel.open(root.resolve(".lock"), CREATE, WRITE, NOFOLLOW_LINKS);
                 var lock = channel.lock()) {
                return action.run();
            }
        }
    }

    @FunctionalInterface
    private interface IoAction<T> {
        T run() throws IOException;
    }
}
