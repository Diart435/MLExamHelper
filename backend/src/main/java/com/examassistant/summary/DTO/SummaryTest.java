package com.examassistant.summary.DTO;

import lombok.AllArgsConstructor;
import lombok.Builder;
import lombok.Data;

import java.math.BigDecimal;
import java.util.List;

@Data
@Builder
@AllArgsConstructor
public class SummaryTest{
    private String title;
    private BigDecimal percentOfCorrect;
    private BigDecimal maxScoreTest;
    private boolean isPassed;
    private int numberOfAttempts;
    private BigDecimal avgPercentTest;
    private BigDecimal bestPercentTest;
    private BigDecimal percentPassedAttempts;
    private BigDecimal dynamics;
    private List<SummaryAttempt> attempts;
}
