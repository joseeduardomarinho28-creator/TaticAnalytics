package com.taticanalytics.controller;

import com.taticanalytics.model.Ball;
import com.taticanalytics.model.FrameData;
import com.taticanalytics.model.Player;
import com.taticanalytics.service.MatchStore;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.ValueSource;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.autoconfigure.web.servlet.WebMvcTest;
import org.springframework.boot.test.mock.mockito.MockBean;
import org.springframework.test.web.servlet.MockMvc;

import java.util.List;
import java.util.Optional;
import java.util.stream.IntStream;

import static org.mockito.Mockito.verifyNoInteractions;
import static org.mockito.Mockito.when;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.content;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

@WebMvcTest(MatchFramesController.class)
class MatchFramesControllerTest {

    @Autowired
    private MockMvc mockMvc;

    @MockBean
    private MatchStore matches;

    @Test
    void returnsOnlyTheRequestedFramesWithTheirPositions() throws Exception {
        FrameData second = new FrameData(2, 0.08);
        second.addEntity(new Player(7, 12.5, 30, 1));
        second.addEntity(new Ball(0, 50, 34));
        when(matches.find("abc")).thenReturn(Optional.of(List.of(
                new FrameData(1, 0.04), second, new FrameData(3, 0.12), new FrameData(4, 0.16))));

        mockMvc.perform(get("/api/v1/analytics/frames?matchId=abc&from=2&to=3"))
                .andExpect(status().isOk())
                .andExpect(content().json("""
                        {"frames": [
                          {"frame_id": 2, "timestamp": 0.08, "entities": [
                            {"id": 7, "type": "player", "team_id": 1, "x": 12.5, "y": 30.0},
                            {"id": 0, "type": "ball", "team_id": null, "x": 50.0, "y": 34.0}
                          ]},
                          {"frame_id": 3, "timestamp": 0.12, "entities": []}
                        ]}
                        """, true));
    }

    @Test
    void acceptsTheLargestWindowAndUsesTheSampleWithoutAMatchId() throws Exception {
        when(matches.sample()).thenReturn(IntStream.rangeClosed(1, 400)
                .mapToObj(id -> new FrameData(id, id / 25.0)).toList());

        mockMvc.perform(get("/api/v1/analytics/frames?from=1&to=300"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.frames.length()").value(300));
    }

    @ParameterizedTest
    @ValueSource(strings = {
            "", "?from=1", "?to=5", "?from=0&to=5", "?from=-3&to=5", "?from=6&to=5", "?from=1&to=301",
            "?from=a&to=5", "?from=1.5&to=5", "?from=1&to=99999999999",
            "?from=1&to=2147483647", "?from=&to=5"})
    void rejectsInvalidRangesBeforeReadingAMatch(String query) throws Exception {
        mockMvc.perform(get("/api/v1/analytics/frames" + query)).andExpect(status().isBadRequest());
        verifyNoInteractions(matches);
    }

    @Test
    void reportsAnUnknownMatch() throws Exception {
        when(matches.find("missing")).thenReturn(Optional.empty());

        mockMvc.perform(get("/api/v1/analytics/frames?matchId=missing&from=1&to=2"))
                .andExpect(status().isNotFound());
    }
}
