package com.taticanalytics.controller;

import com.taticanalytics.model.FrameData;
import com.taticanalytics.service.FrameWindow;
import com.taticanalytics.service.MatchStore;
import org.springframework.http.HttpStatus;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;
import org.springframework.web.server.ResponseStatusException;

import java.io.IOException;
import java.util.List;

/** Read-only entity positions for a bounded frame range, used to draw overlays on the match video. */
@RestController
@RequestMapping("/api/v1/analytics")
public class MatchFramesController {
    private final MatchStore matches;

    public MatchFramesController(MatchStore matches) {
        this.matches = matches;
    }

    @GetMapping("/frames")
    public FrameWindow frames(
            @RequestParam(name = "from", required = false) Integer from,
            @RequestParam(name = "to", required = false) Integer to,
            @RequestParam(name = "matchId", required = false) String matchId) throws IOException {
        if (from == null || to == null || from < 1 || to < from || to - from >= FrameWindow.MAX_FRAMES) {
            throw new IllegalArgumentException("Parameters 'from' and 'to' must be integers with 1 <= from <= to "
                    + "covering at most " + FrameWindow.MAX_FRAMES + " frames");
        }
        List<FrameData> frames = matchId == null ? matches.sample() : matches.find(matchId).orElseThrow(() ->
                new ResponseStatusException(HttpStatus.NOT_FOUND,
                        "Partida não encontrada. Confira o matchId ou envie o arquivo novamente."));
        return FrameWindow.of(frames, from, to);
    }
}
