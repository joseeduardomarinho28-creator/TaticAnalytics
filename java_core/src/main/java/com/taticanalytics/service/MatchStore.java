package com.taticanalytics.service;

import com.taticanalytics.io.JsonFrameParser;
import com.taticanalytics.model.FrameData;
import org.springframework.stereotype.Service;

import java.io.IOException;
import java.io.InputStream;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Optional;
import java.util.UUID;

@Service
public class MatchStore {
    private static final int MAX_UPLOADS = 4;

    private final JsonFrameParser parser;
    private final LinkedHashMap<String, List<FrameData>> uploads = new LinkedHashMap<>();
    private final Object sampleLock = new Object();
    private List<FrameData> sample;

    public MatchStore(JsonFrameParser parser) {
        this.parser = parser;
    }

    public List<FrameData> sample() throws IOException {
        synchronized (sampleLock) {
            if (sample == null) {
                sample = prepareForPublication(parser.loadSampleData());
            }
            return sample;
        }
    }

    public Optional<List<FrameData>> find(String matchId) {
        synchronized (uploads) {
            return Optional.ofNullable(uploads.get(matchId));
        }
    }

    public synchronized String register(InputStream input) throws IOException {
        // Only one upload is parsed at a time. Readers can continue using matches already loaded.
        List<FrameData> frames = prepareForPublication(parser.parseUpload(input));
        String matchId = UUID.randomUUID().toString();
        synchronized (uploads) {
            if (uploads.size() == MAX_UPLOADS) {
                uploads.remove(uploads.keySet().iterator().next());
            }
            uploads.put(matchId, frames);
        }
        return matchId;
    }

    // Every list returned by this store is frozen and may be read by several threads at once. The parser
    // creates new frames and entities on each load, so the store is their exclusive owner and can freeze them.
    // This runs BEFORE the list is stored under a lock; readers take the same lock, so they see it frozen.
    // An evicted match stays usable, and in memory, while a reader still holds its list.
    private static List<FrameData> prepareForPublication(List<FrameData> parsedFrames) {
        List<FrameData> frames = List.copyOf(parsedFrames);
        frames.forEach(FrameData::freeze);
        return frames;
    }
}
