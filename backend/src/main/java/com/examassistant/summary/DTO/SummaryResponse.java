package com.examassistant.summary.DTO;

import lombok.AllArgsConstructor;
import lombok.Data;

import java.math.BigDecimal;
import java.util.List;

@Data
@AllArgsConstructor
public class SummaryResponse {
    private List<SummaryTest> summary;
    private BigDecimal avgScoreCourse;
}
