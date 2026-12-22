package com.taticanalytics;

import com.taticanalytics.service.AnalyticsService;
import com.taticanalytics.service.HandshakeService;
import java.io.IOException;
import java.nio.channels.FileChannel;
import java.nio.channels.FileLock;
import java.nio.file.Path;
import java.nio.file.StandardOpenOption;

// SPRING BOOT IMPORTS
import org.springframework.beans.factory.annotation.Value;
import org.springframework.boot.SpringApplication;
import org.springframework.boot.autoconfigure.SpringBootApplication;
import org.springframework.context.annotation.Bean;

// SPRING BOOT CONCEPT: @SpringBootApplication
// This is a "meta-annotation" that combines three crucial Spring Boot annotations under the hood:
// 1. @Configuration: Tags this class as a source of bean definitions for the Spring IoC container.
// 2. @EnableAutoConfiguration: Tells Spring Boot to start adding beans based on classpath settings,
//    other beans, and property settings (e.g., auto-configuring an embedded Tomcat web server).
// 3. @ComponentScan: Tells Spring to scan for other components, services, and REST controllers 
//    in the com.taticanalytics package hierarchy.
@SpringBootApplication
public class Application {
    // Keep the lock until the server process exits, including when the parent pipe closes.
    private static FileLock workspaceLock;

    // STANDARD JAVA ENTRY POINT
    // Every standalone Java application starts execution here. 
    // Spring Boot leverages this standard lifecycle to bootstrap the framework.
    public static void main(String[] args) throws IOException {
        // Note: handshake-stdin consumes the first line of System.in and expects the parent
        // (Tauri, which uses a Windows Job Object) to close stdin right after. Do not combine
        // handshake-stdin with parent-pipe, because watchDesktopProcess halts on stdin EOF.
        if (Boolean.getBoolean("taticanalytics.server.handshake-stdin")) {
            HandshakeService.configureSecretFromStdin(System.in);
        }
        if (Boolean.getBoolean("taticanalytics.server.parent-pipe")) {
            watchDesktopProcess();
            String lockPath = System.getProperty("taticanalytics.server.workspace-lock");
            if (lockPath != null) {
                workspaceLock = FileChannel.open(Path.of(lockPath),
                        StandardOpenOption.CREATE, StandardOpenOption.WRITE).lock();
            }
        }
        
        // BOOTSTRAP METHOD
        // SpringApplication.run() initializes the ApplicationContext (IoC container),
        // registers components like @Service and @Component classes, and spins up 
        // the embedded web server (Tomcat on port 8080).
        SpringApplication.run(Application.class, args);
    }

    @Bean
    AnalyticsService analyticsService(@Value("${taticanalytics.speed.time-weighted:false}") boolean timeWeighted) {
        return new AnalyticsService(timeWeighted);
    }

    private static void watchDesktopProcess() {
        Thread watcher = new Thread(() -> {
            try {
                // The desktop process holds the write end open for its entire lifetime.
                while (System.in.read() != -1) {
                    // Only EOF signals that the desktop process has closed.
                }
            } catch (IOException closedPipe) {
                // Windows can also report a broken pipe when the writer exits.
            }
            Runtime.getRuntime().halt(0);
        }, "desktop-process-watch");
        watcher.setDaemon(true);
        watcher.start();
    }
}
