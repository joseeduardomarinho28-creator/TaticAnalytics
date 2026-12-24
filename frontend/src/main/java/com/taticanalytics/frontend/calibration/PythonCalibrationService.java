package com.taticanalytics.frontend.calibration;

import com.fasterxml.jackson.databind.ObjectMapper;
import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.Comparator;
import java.util.List;
import java.util.Map;
import java.util.concurrent.TimeUnit;

/** A private folder per editor. Never execute a script supplied by the video or report. */
final class PythonCalibrationService implements AutoCloseable {
    record Request(String video, String report, int frame, List<CalibrationSession.Point> points) {}
    record Response(int frame, int count, boolean missing, Map<String, double[]> landmarks) {}

    private final ObjectMapper json = new ObjectMapper();
    private final Path folder = Files.createTempDirectory("tatic-camera-");
    private final Path video;
    private Path report;

    PythonCalibrationService(Path video, Path report) throws IOException {
        this.video = video;
        this.report = report;
    }

    Path image() { return folder.resolve("view.png"); }

    Response render(CalibrationSession.Snapshot input) throws Exception {
        var request = new Request(video.toString(), report == null ? null : report.toString(),
                input.frame(), input.points());
        json.writeValue(folder.resolve("request.json").toFile(), request);
        String python = System.getenv().getOrDefault("TATIC_PYTHON", "python");
        String root = System.getenv().getOrDefault("TATIC_CV",
                Files.isDirectory(Path.of("cv_pipeline")) ? "cv_pipeline" : "../cv_pipeline");
        Path script = Path.of(root, "src", "assisted_camera.py").toAbsolutePath().normalize();
        if (!Files.isRegularFile(script)) throw new IOException("TATIC_CV • " + script);
        Path log = folder.resolve("python.log");
        Process process = new ProcessBuilder(python, "-X", "utf8", script.toString(), folder.toString())
                .redirectErrorStream(true).redirectOutput(log.toFile()).start();
        try {
            if (!process.waitFor(30, TimeUnit.MINUTES)) throw new IOException("Python timeout");
            if (process.exitValue() != 0) {
                String message = Files.readString(log).strip();
                throw new IOException(message.substring(Math.max(0, message.length() - 500)));
            }
            return json.readValue(folder.resolve("response.json").toFile(), Response.class);
        } finally {
            if (process.isAlive()) process.destroyForcibly().waitFor();
        }
    }

    void save(Path destination) throws IOException {
        // No REPLACE_EXISTING. An edit must never overwrite the source.
        Files.copy(folder.resolve("candidate.json"), destination);
        report = destination;
    }

    @Override public void close() throws IOException {
        try (var paths = Files.walk(folder)) {
            for (Path path : paths.sorted(Comparator.reverseOrder()).toList()) Files.deleteIfExists(path);
        }
    }
}
