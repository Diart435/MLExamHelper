package com.examassistant.summary.controller;

import com.examassistant.common.DTO.ApiError;
import com.examassistant.security.model.CustomUserDetails;
import com.examassistant.summary.DTO.SummaryResponse;
import com.examassistant.summary.DTO.SummaryTest;
import com.examassistant.summary.service.SummaryService;
import io.swagger.v3.oas.annotations.Operation;
import io.swagger.v3.oas.annotations.media.Content;
import io.swagger.v3.oas.annotations.media.Schema;
import io.swagger.v3.oas.annotations.responses.ApiResponse;
import io.swagger.v3.oas.annotations.responses.ApiResponses;
import lombok.RequiredArgsConstructor;
import org.springframework.http.ResponseEntity;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.security.core.userdetails.UserDetails;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;

import java.util.List;

@RestController
@RequiredArgsConstructor
@RequestMapping("/api/summary")
public class SummaryController {
    private final SummaryService summaryService;

    @Operation(summary = "Get a summary",
            description = "Returns a summary")
    @ApiResponses(value = {
            @ApiResponse(responseCode = "200", description = "summary sent")
    })
    @GetMapping
    public ResponseEntity<List<SummaryTest>> getSummary(@AuthenticationPrincipal CustomUserDetails user){
        return ResponseEntity.ok(summaryService.getSummary(user.getUserId()));
    }
}
