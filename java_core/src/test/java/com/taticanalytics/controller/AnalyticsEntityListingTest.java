package com.taticanalytics.controller;

import com.taticanalytics.io.JsonFrameParser;
import com.taticanalytics.model.Ball;
import com.taticanalytics.model.FrameData;
import com.taticanalytics.model.Player;
import com.taticanalytics.model.Referee;
import com.taticanalytics.service.AnalyticsService;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.autoconfigure.web.servlet.WebMvcTest;
import org.springframework.boot.test.mock.mockito.MockBean;
import org.springframework.context.annotation.Import;
import org.springframework.http.MediaType;
import org.springframework.test.web.servlet.MockMvc;

import java.util.List;

import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.content;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

@WebMvcTest(AnalyticsController.class)
@Import(AnalyticsService.class)
class AnalyticsEntityListingTest {

    @Autowired
    private MockMvc mockMvc;

    @MockBean
    private JsonFrameParser frameParser;

    @Test
    void shouldListAllEntityTypesWithFrameCountsAsJson() throws Exception {
        FrameData first = new FrameData(1, 0.0);
        first.addEntity(new Referee(1000, 10, 10));
        first.addEntity(new Ball(0, 10, 10));
        first.addEntity(new Ball(0, 11, 10));
        first.addEntity(new Player(7, 12, 10, 1));

        FrameData second = new FrameData(2, 0.1);
        second.addEntity(new Ball(0, 11, 10));
        second.addEntity(new Player(7, 13, 10, 2));

        FrameData third = new FrameData(3, 0.2);
        third.addEntity(new Player(1000, 10, 10, 2));
        third.addEntity(new Ball(0, 12, 10));
        when(frameParser.loadSampleData()).thenReturn(List.of(first, second, third));

        mockMvc.perform(get("/api/v1/analytics/players"))
                .andExpect(status().isOk())
                .andExpect(content().contentTypeCompatibleWith(MediaType.APPLICATION_JSON))
                .andExpect(content().json("""
                        [
                          {"id": 0, "type": "ball", "team_id": null, "frame_count": 3},
                          {"id": 7, "type": "player", "team_id": null, "frame_count": 2},
                          {"id": 1000, "type": "player", "team_id": 2, "frame_count": 1},
                          {"id": 1000, "type": "referee", "team_id": null, "frame_count": 1}
                        ]
                        """, true));

        verify(frameParser).loadSampleData();
    }

    @Test
    void shouldReturnAnEmptyJsonArrayForAMatchWithoutEntities() throws Exception {
        when(frameParser.loadSampleData()).thenReturn(List.of(new FrameData(1, 0.0)));

        mockMvc.perform(get("/api/v1/analytics/players"))
                .andExpect(status().isOk())
                .andExpect(content().contentTypeCompatibleWith(MediaType.APPLICATION_JSON))
                .andExpect(content().string("[]"));
    }
}
