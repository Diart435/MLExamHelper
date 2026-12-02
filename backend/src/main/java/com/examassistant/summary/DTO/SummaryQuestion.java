package com.examassistant.summary.DTO;

import lombok.AllArgsConstructor;
import lombok.Builder;
import lombok.Data;
import lombok.NoArgsConstructor;

import java.math.BigDecimal;
import java.util.UUID;

@Data
@Builder
@AllArgsConstructor
@NoArgsConstructor
public class SummaryQuestion {
    private UUID questionId;
    private String text;
    private BigDecimal difficultyQuestion;
    private boolean isCorrect;
    private BigDecimal score;
}
