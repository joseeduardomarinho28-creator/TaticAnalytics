package com.taticanalytics.frontend.controller;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertNull;

import java.lang.reflect.Field;
import java.lang.reflect.Method;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicReference;

import org.junit.jupiter.api.BeforeAll;
import org.junit.jupiter.api.Test;

import com.fasterxml.jackson.databind.ObjectMapper;
import com.taticanalytics.frontend.model.PlayerStats;
import com.taticanalytics.frontend.text.UiText;

import javafx.application.Platform;
import javafx.fxml.FXMLLoader;
import javafx.scene.control.Label;

class PlayerStatsControllerTest {

    @BeforeAll
    static void startJavaFx() throws Exception {
        CountDownLatch latch = new CountDownLatch(1);
        try {
            Platform.startup(latch::countDown);
        } catch (IllegalStateException alreadyStarted) {
            latch.countDown();
        }
        latch.await(10, TimeUnit.SECONDS);
    }

    @Test
    void missingHighIntensityAndAccelerationFieldsDeserializeAsNull() throws Exception {
        String legacyJson = """
                {"totalDistance": 120.5, "maxSpeed": 6.0, "maxSpeedKmh": 21.6, "sprintCount": 1}
                """;
        PlayerStats stats = new ObjectMapper().readValue(legacyJson, PlayerStats.class);

        assertNull(stats.highIntensityDistance());
        assertNull(stats.maxAcceleration());
        assertNull(stats.maxDeceleration());
        assertEquals(0, stats.accelerationCount());
        assertEquals(0, stats.decelerationCount());
    }

    @Test
    void unavailableHighIntensityAndAccelerationShowUnavailableText() throws Exception {
        AtomicReference<Throwable> failure = new AtomicReference<>();
        CountDownLatch done = new CountDownLatch(1);
        Platform.runLater(() -> {
            try {
                FXMLLoader loader = new FXMLLoader(
                        PlayerStatsController.class.getResource("/fxml/player-stats.fxml"),
                        UiText.resources());
                loader.load();
                PlayerStatsController controller = loader.getController();

                PlayerStats noAccelData = new PlayerStats(120.5, 6.0, 21.6, 1, null, null, 0, 0, null, 0);
                Method showStats = PlayerStatsController.class.getDeclaredMethod("showStats", long.class, PlayerStats.class);
                showStats.setAccessible(true);
                showStats.invoke(controller, 0L, noAccelData);

                assertEquals(UiText.text("value.unavailable"), label(controller, "highIntensityValue").getText());
                assertEquals(UiText.text("value.unavailable"), label(controller, "accelerationValue").getText());
                assertEquals(UiText.text("value.unavailable"), label(controller, "decelerationValue").getText());
                assertEquals(UiText.text("stats.acceleration.window"), label(controller, "accelerationNote").getText());
                assertEquals(UiText.text("stats.deceleration.window"), label(controller, "decelerationNote").getText());
            } catch (Throwable t) {
                failure.set(t);
            } finally {
                done.countDown();
            }
        });
        done.await(10, TimeUnit.SECONDS);
        if (failure.get() != null) {
            throw new AssertionError(failure.get());
        }
    }

    private static Label label(PlayerStatsController controller, String fieldName) throws Exception {
        Field field = PlayerStatsController.class.getDeclaredField(fieldName);
        field.setAccessible(true);
        return (Label) field.get(controller);
    }
}
