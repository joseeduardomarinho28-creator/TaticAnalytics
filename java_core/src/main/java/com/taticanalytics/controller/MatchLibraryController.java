package com.taticanalytics.controller;

import com.taticanalytics.io.InvalidTrackingDataException;
import com.taticanalytics.service.MatchLibrary;
import com.taticanalytics.service.MatchLibrary.Entry;
import com.taticanalytics.service.MatchLibrary.Metadata;
import com.taticanalytics.service.MatchLibrary.SaveResult;
import com.taticanalytics.service.MatchLibrary.SourceVideo;
import com.taticanalytics.service.MatchStore;
import org.springframework.http.HttpStatus;
import org.springframework.http.MediaType;
import org.springframework.http.ResponseEntity;
import org.springframework.http.converter.HttpMessageNotReadableException;
import org.springframework.web.bind.annotation.*;
import org.springframework.web.multipart.MultipartFile;
import org.springframework.web.server.ResponseStatusException;

import java.io.IOException;
import java.io.InputStream;
import java.util.List;
import java.util.Map;

@RestController
@RequestMapping("/api/v1/analytics/library")
public class MatchLibraryController {
    private final MatchLibrary library;
    private final MatchStore matches;

    public MatchLibraryController(MatchLibrary library, MatchStore matches) {
        this.library = library;
        this.matches = matches;
    }

    @PostMapping(consumes = MediaType.MULTIPART_FORM_DATA_VALUE)
    public ResponseEntity<SaveResult> save(@RequestPart("file") MultipartFile file,
                                           @RequestPart("metadata") Metadata metadata,
                                           @RequestPart(value = "sourceVideo", required = false) SourceVideo sourceVideo,
                                           @RequestParam(value = "trackingSha256", required = false) String sha256,
                                           @RequestParam(value = "replaceId", required = false) String replaceId,
                                           @RequestParam(value = "replaceHash", required = false) String replaceHash)
            throws IOException {
        try (InputStream tracking = file.getInputStream()) {
            SaveResult result = library.save(tracking, metadata, sourceVideo, sha256, replaceId, replaceHash);
            return ResponseEntity.status(result.created() ? HttpStatus.CREATED : HttpStatus.OK).body(result);
        } catch (InvalidTrackingDataException ex) {
            throw new ResponseStatusException(HttpStatus.BAD_REQUEST, "Invalid tracking JSON", ex);
        } catch (IllegalArgumentException ex) {
            throw new ResponseStatusException(HttpStatus.CONFLICT, ex.getMessage(), ex);
        }
    }

    @GetMapping
    public List<Entry> list() throws IOException {
        return library.list();
    }

    @PutMapping(path = "/{id}", consumes = MediaType.APPLICATION_JSON_VALUE)
    public Entry edit(@PathVariable("id") String id, @RequestBody Metadata metadata) throws IOException {
        return library.edit(id, metadata).orElseThrow(MatchLibraryController::notFound);
    }

    @DeleteMapping("/{id}")
    @ResponseStatus(HttpStatus.NO_CONTENT)
    public void delete(@PathVariable("id") String id) throws IOException {
        if (!library.delete(id)) {
            throw notFound();
        }
    }

    @PostMapping("/{id}/open")
    @ResponseStatus(HttpStatus.CREATED)
    public MatchStore.Registration open(@PathVariable("id") String id) throws IOException {
        try {
            return library.readTracking(id, matches::registerWithTiming)
                    .orElseThrow(MatchLibraryController::notFound);
        } catch (InvalidTrackingDataException ex) {
            throw new ResponseStatusException(HttpStatus.CONFLICT, "Stored tracking JSON is invalid", ex);
        }
    }

    @ExceptionHandler(HttpMessageNotReadableException.class)
    public ResponseEntity<Map<String, String>> invalidMetadata() {
        return ResponseEntity.badRequest().body(Map.of("message",
                "Provide homeTeam and awayTeam (1 to 120 characters), optional competition, and valid hex/rgb() team colors"));
    }

    private static ResponseStatusException notFound() {
        return new ResponseStatusException(HttpStatus.NOT_FOUND, "Library entry not found");
    }
}
