package com.examassistant.summary;

import java.util.UUID;

public interface CourseMetricsProjection {
    UUID getTestId();
    String getTitle();
    Long getTotalAttempts();
    Double getAvgScore();
    Double getBestScore();
    Double getSuccessRate();
    Double getStudentsPassedRate();
    Double getUserAvg();
    Double getUserBest();
    Long getUserAttempts();
    Double getLastDynamics();
}
