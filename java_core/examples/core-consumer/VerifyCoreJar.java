import java.io.IOException;
import java.io.InputStream;
import java.io.PrintWriter;
import java.io.StringWriter;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.Enumeration;
import java.util.List;
import java.util.Set;
import java.util.TreeSet;
import java.util.jar.Attributes;
import java.util.jar.JarEntry;
import java.util.jar.JarFile;
import java.util.jar.Manifest;
import java.util.spi.ToolProvider;

/**
 * Verifies the TA-86 packaging boundary for both JARs built by java_core:
 * 1. The classified core JAR contains all expected core classes, excludes API,
 *    Spring Boot packaging, and application resources, and only references
 *    java.base, core classes, and the documented optional annotations.
 * 2. The main executable JAR keeps the Spring Boot API entry point, resources,
 *    nested libraries, and byte-identical core classes under BOOT-INF/classes/.
 *
 * Lives outside src/ so Maven never compiles or packages it into either JAR.
 */
public class VerifyCoreJar {

    private static final Set<String> REQUIRED_CORE_CLASSES = Set.of(
            "com/taticanalytics/model/Ball.class",
            "com/taticanalytics/model/Entity.class",
            "com/taticanalytics/model/FrameData.class",
            "com/taticanalytics/model/GameStatus.class",
            "com/taticanalytics/model/HeatmapGrid.class",
            "com/taticanalytics/model/Player.class",
            "com/taticanalytics/model/PlayerStats.class",
            "com/taticanalytics/model/Referee.class",
            "com/taticanalytics/model/TrackedEntitySummary.class",
            "com/taticanalytics/service/AnalyticsService.class",
            "com/taticanalytics/service/event/PossessionChangeEvent.class",
            "com/taticanalytics/service/event/PossessionObserver.class",
            "com/taticanalytics/service/event/PossessionTimelineObserver.class",
            "com/taticanalytics/service/strategy/DistanceSpeedStrategy.class",
            "com/taticanalytics/service/strategy/HeatmapStrategy.class",
            "com/taticanalytics/service/strategy/MetricCalculationStrategy.class",
            "com/taticanalytics/service/strategy/MetricParams.class",
            "com/taticanalytics/service/strategy/PossessionStrategy.class",
            "com/taticanalytics/util/MatchConstants.class"
    );

    private static final Set<String> ALLOWED_CORE_METADATA = Set.of(
            "META-INF/MANIFEST.MF",
            "META-INF/maven/com.taticanalytics/java_core/pom.xml",
            "META-INF/maven/com.taticanalytics/java_core/pom.properties"
    );

    private static final List<String> FORBIDDEN_CORE_MANIFEST_ATTRS = List.of(
            "Start-Class",
            "Main-Class",
            "Spring-Boot-Version",
            "Spring-Boot-Classes",
            "Spring-Boot-Lib"
    );

    private static final Set<String> ALLOWED_UNRESOLVED_ANNOTATIONS = Set.of(
            "com.fasterxml.jackson.annotation.JsonInclude",
            "com.fasterxml.jackson.annotation.JsonInclude$Include",
            "com.fasterxml.jackson.annotation.JsonProperty",
            "org.springframework.stereotype.Service"
    );

    private static final String EXPECTED_START_CLASS = "com.taticanalytics.Application";
    private static final String EXPECTED_MAIN_CLASS = "org.springframework.boot.loader.launch.JarLauncher";

    public static void main(String[] args) throws IOException {
        if (args.length != 2) {
            throw new IllegalArgumentException(
                    "Usage: java VerifyCoreJar.java <core-jar> <executable-jar>");
        }

        Path coreJarPath = Path.of(args[0]);
        Path mainJarPath = Path.of(args[1]);
        List<String> errors = new ArrayList<>();

        if (!Files.isRegularFile(coreJarPath)) {
            errors.add("Core JAR not found: " + coreJarPath);
        }
        if (!Files.isRegularFile(mainJarPath)) {
            errors.add("Executable JAR not found: " + mainJarPath);
        }
        if (!errors.isEmpty()) {
            fail(errors);
        }

        Set<String> coreClassEntries = new TreeSet<>();
        verifyCoreJar(coreJarPath, coreClassEntries, errors);
        verifyCoreBytecodeDependencies(coreJarPath, errors);
        verifyMainExecutableJar(mainJarPath, coreJarPath, coreClassEntries, errors);

        if (!errors.isEmpty()) {
            fail(errors);
        }

        System.out.println("Core JAR boundary: OK (" + coreClassEntries.size()
                + " core classes verified; executable JAR intact)");
    }

    private static void verifyCoreJar(Path coreJarPath, Set<String> coreClassEntries, List<String> errors)
            throws IOException {
        try (JarFile coreJar = new JarFile(coreJarPath.toFile())) {
            Manifest manifest = coreJar.getManifest();
            if (manifest == null) {
                errors.add("Core JAR is missing META-INF/MANIFEST.MF");
            } else {
                Attributes attrs = manifest.getMainAttributes();
                for (String forbiddenAttr : FORBIDDEN_CORE_MANIFEST_ATTRS) {
                    String value = attrs.getValue(forbiddenAttr);
                    if (value != null) {
                        errors.add("Core JAR manifest must not declare " + forbiddenAttr + " (found: " + value + ")");
                    }
                }
            }

            Enumeration<JarEntry> entries = coreJar.entries();
            while (entries.hasMoreElements()) {
                JarEntry entry = entries.nextElement();
                if (entry.isDirectory()) {
                    continue;
                }
                String name = entry.getName();
                if (ALLOWED_CORE_METADATA.contains(name)) {
                    continue;
                }
                if (isAllowedCoreClass(name)) {
                    coreClassEntries.add(name);
                    continue;
                }
                errors.add(describeForbiddenEntry(name));
            }
        }

        for (String required : REQUIRED_CORE_CLASSES) {
            if (!coreClassEntries.contains(required)) {
                errors.add("Core JAR is missing expected class: " + required);
            }
        }
    }

    private static boolean isAllowedCoreClass(String name) {
        if (!name.endsWith(".class")) {
            return false;
        }
        return name.startsWith("com/taticanalytics/model/")
                || name.equals("com/taticanalytics/service/AnalyticsService.class")
                || name.startsWith("com/taticanalytics/service/AnalyticsService$")
                || name.startsWith("com/taticanalytics/service/event/")
                || name.startsWith("com/taticanalytics/service/strategy/")
                || name.equals("com/taticanalytics/util/MatchConstants.class");
    }

    private static String describeForbiddenEntry(String name) {
        if (name.startsWith("BOOT-INF/")
                || name.startsWith("org/springframework/")
                || name.endsWith(".jar")) {
            return "Spring Boot or bundled dependency entry found in core JAR: " + name;
        }
        if (name.endsWith(".class")) {
            return "Excluded API or non-core class found in core JAR: " + name;
        }
        return "Application resource or unexpected non-class entry found in core JAR: " + name;
    }

    private static void verifyCoreBytecodeDependencies(Path coreJarPath, List<String> errors) {
        ToolProvider jdeps = ToolProvider.findFirst("jdeps")
                .orElseThrow(() -> new IllegalStateException("JDK tool 'jdeps' is not available"));

        StringWriter out = new StringWriter();
        StringWriter err = new StringWriter();
        // -filter:none is required: by default jdeps hides dependencies within the same
        // package, e.g. AnalyticsService on an excluded class of the service package.
        int exitCode = jdeps.run(new PrintWriter(out), new PrintWriter(err),
                "-verbose:class", "-filter:none", coreJarPath.toString());
        if (exitCode != 0) {
            errors.add("jdeps failed with exit code " + exitCode + ": " + err.toString().trim());
            return;
        }

        String jarFileName = coreJarPath.getFileName().toString();
        int classDepsChecked = 0;

        for (String line : out.toString().lines().toList()) {
            if (line.isBlank() || !Character.isWhitespace(line.charAt(0))) {
                continue;
            }
            int arrowIndex = line.indexOf(" -> ");
            if (arrowIndex < 0) {
                continue;
            }
            String source = line.substring(0, arrowIndex).trim();
            String rhs = line.substring(arrowIndex + 4).trim();
            int splitIndex = indexOfWhitespace(rhs);
            if (splitIndex < 0) {
                errors.add("Unexpected jdeps output line: " + line);
                continue;
            }
            String target = rhs.substring(0, splitIndex).trim();
            String origin = rhs.substring(splitIndex).trim();
            classDepsChecked++;

            if ("java.base".equals(origin) || jarFileName.equals(origin)) {
                continue;
            }
            if ("not found".equals(origin)) {
                if (!ALLOWED_UNRESOLVED_ANNOTATIONS.contains(target)) {
                    errors.add("Core class " + source + " has disallowed external dependency: " + target);
                }
                continue;
            }
            errors.add("Core class " + source + " depends on unexpected module/archive '" + origin
                    + "' via " + target);
        }

        if (classDepsChecked == 0) {
            errors.add("jdeps reported no class dependencies for " + coreJarPath);
        }
    }

    private static int indexOfWhitespace(String value) {
        for (int i = 0; i < value.length(); i++) {
            if (Character.isWhitespace(value.charAt(i))) {
                return i;
            }
        }
        return -1;
    }

    private static void verifyMainExecutableJar(
            Path mainJarPath, Path coreJarPath, Set<String> coreClassEntries, List<String> errors)
            throws IOException {
        try (JarFile mainJar = new JarFile(mainJarPath.toFile());
             JarFile coreJar = new JarFile(coreJarPath.toFile())) {

            Manifest manifest = mainJar.getManifest();
            if (manifest == null) {
                errors.add("Executable JAR is missing META-INF/MANIFEST.MF");
            } else {
                Attributes attrs = manifest.getMainAttributes();
                String startClass = attrs.getValue("Start-Class");
                if (!EXPECTED_START_CLASS.equals(startClass)) {
                    errors.add("Executable JAR Start-Class mismatch: expected "
                            + EXPECTED_START_CLASS + ", got " + startClass);
                }
                String mainClass = attrs.getValue("Main-Class");
                if (!EXPECTED_MAIN_CLASS.equals(mainClass)) {
                    errors.add("Executable JAR Main-Class mismatch: expected "
                            + EXPECTED_MAIN_CLASS + ", got " + mainClass);
                }
                String bootVersion = attrs.getValue("Spring-Boot-Version");
                if (bootVersion == null || bootVersion.isBlank()) {
                    errors.add("Executable JAR manifest is missing Spring-Boot-Version");
                }
            }

            for (String requiredEntry : List.of(
                    "BOOT-INF/classes/com/taticanalytics/Application.class",
                    "BOOT-INF/classes/application.properties",
                    "BOOT-INF/classes/tracking_sample.json")) {
                if (mainJar.getJarEntry(requiredEntry) == null) {
                    errors.add("Executable JAR is missing expected API entry: " + requiredEntry);
                }
            }

            boolean hasBootLibs = false;
            Enumeration<JarEntry> entries = mainJar.entries();
            while (entries.hasMoreElements()) {
                String name = entries.nextElement().getName();
                if (name.startsWith("BOOT-INF/lib/") && name.endsWith(".jar")) {
                    hasBootLibs = true;
                    break;
                }
            }
            if (!hasBootLibs) {
                errors.add("Executable JAR has no nested dependency JARs under BOOT-INF/lib/");
            }

            for (String coreClass : coreClassEntries) {
                JarEntry mainClassEntry = mainJar.getJarEntry("BOOT-INF/classes/" + coreClass);
                if (mainClassEntry == null) {
                    errors.add("Executable JAR is missing core class: BOOT-INF/classes/" + coreClass);
                    continue;
                }
                byte[] coreBytes = readEntryBytes(coreJar, coreJar.getJarEntry(coreClass));
                byte[] mainBytes = readEntryBytes(mainJar, mainClassEntry);
                if (!Arrays.equals(coreBytes, mainBytes)) {
                    errors.add("Bytecode mismatch between core JAR and executable JAR for " + coreClass);
                }
            }
        }
    }

    private static byte[] readEntryBytes(JarFile jar, JarEntry entry) throws IOException {
        try (InputStream in = jar.getInputStream(entry)) {
            return in.readAllBytes();
        }
    }

    private static void fail(List<String> errors) {
        System.err.println("Core JAR boundary check FAILED:");
        for (String error : errors) {
            System.err.println(" - " + error);
        }
        System.exit(1);
    }
}
