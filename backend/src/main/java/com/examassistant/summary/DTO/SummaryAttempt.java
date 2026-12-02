package com.examassistant.summary.DTO;

import lombok.AllArgsConstructor;
import lombok.Builder;
import lombok.Data;
import lombok.NoArgsConstructor;

import java.math.BigDecimal;
import java.util.List;
import java.util.UUID;

@Data
@Builder
@AllArgsConstructor
@NoArgsConstructor
public class SummaryAttempt {
    private UUID attemptId;
    private BigDecimal score;
    private List<SummaryQuestion> questions;
}
