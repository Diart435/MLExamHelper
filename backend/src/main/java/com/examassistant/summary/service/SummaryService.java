package com.examassistant.summary.service;

import com.examassistant.courses.CourseService;
import com.examassistant.summary.DTO.SummaryAttempt;
import com.examassistant.summary.DTO.SummaryQuestion;
import com.examassistant.summary.DTO.SummaryTest;
import com.examassistant.summary.repository.SummaryRepository;
import lombok.RequiredArgsConstructor;
import org.springframework.stereotype.Service;

import java.math.BigDecimal;
import java.util.List;
import java.util.Map;
import java.util.UUID;
import java.util.stream.Collectors;

@Service
@RequiredArgsConstructor
public class SummaryService {
    private final SummaryRepository repository;
    private final CourseService courseService;

    public List<SummaryTest> getSummary(UUID userId){
        List<UUID> uuids = courseService.findAllCourseIds(userId);
        return getFullSummary(uuids, userId, 60);
    }
    private List<SummaryTest> getFullSummary(List<UUID> courseIds, UUID userId, double passingThreshold) {
        List<Object[]> metricRows = repository.findAllMetricsForCourses(courseIds, userId, passingThreshold);
        if (metricRows.isEmpty()) return List.of();

        List<UUID> testIds = metricRows.stream().map(row -> (UUID) row[1]).toList();

        List<Object[]> attemptRows = repository.findAttemptsForTests(testIds, userId);
        List<UUID> attemptIds = attemptRows.stream().map(row -> (UUID) row[1]).toList();

        List<Object[]> questionRows = attemptIds.isEmpty() ? List.of() : repository.findQuestionsForAttempts(attemptIds);

        Map<UUID, List<SummaryQuestion>> questionsByAttempt = questionRows.stream()
                .map(row -> {
                    UUID attemptId = (UUID) row[0];
                    BigDecimal difficulty = row[5] != null ? BigDecimal.valueOf(((Number) row[5]).doubleValue()) : BigDecimal.ZERO;
                    SummaryQuestion q = new SummaryQuestion(
                            (UUID) row[1], (String) row[2], difficulty,
                            (boolean) row[3],
                            row[4] != null ? BigDecimal.valueOf(((Number) row[4]).doubleValue()) : BigDecimal.ZERO
                    );
                    return Map.entry(attemptId, q);
                })
                .collect(Collectors.groupingBy(Map.Entry::getKey,
                        Collectors.mapping(Map.Entry::getValue, Collectors.toList())));

        Map<UUID, List<SummaryAttempt>> attemptsByTest = attemptRows.stream()
                .map(row -> {
                    UUID testId = (UUID) row[0];
                    UUID attemptId = (UUID) row[1];
                    BigDecimal score = row[2] != null ? BigDecimal.valueOf(((Number) row[2]).doubleValue()) : BigDecimal.ZERO;
                    List<SummaryQuestion> questions = questionsByAttempt.getOrDefault(attemptId, List.of());
                    return Map.entry(testId, new SummaryAttempt(attemptId, score, questions));
                })
                .collect(Collectors.groupingBy(Map.Entry::getKey,
                        Collectors.mapping(Map.Entry::getValue, Collectors.toList())));

        // 7. Собираем итоговые SummaryTest
        return metricRows.stream().map(row -> {
            UUID testId = (UUID) row[1];
            String title = (String) row[2];
            BigDecimal maxScore = row[5] != null ? BigDecimal.valueOf(((Number) row[5]).doubleValue()) : BigDecimal.ZERO;
            BigDecimal avgPercent = row[4] != null ? BigDecimal.valueOf(((Number) row[4]).doubleValue()) : BigDecimal.ZERO;
            BigDecimal percentPassed = row[6] != null ? BigDecimal.valueOf(((Number) row[6]).doubleValue()) : BigDecimal.ZERO;
            BigDecimal dynamics = row[11] != null ? BigDecimal.valueOf(((Number) row[11]).doubleValue()) : BigDecimal.ZERO;
            int numberOfAttempts = row[10] != null ? ((Number) row[10]).intValue() : 0;
            BigDecimal userBest = row[9] != null ? BigDecimal.valueOf(((Number) row[9]).doubleValue()) : BigDecimal.ZERO;

            boolean isPassed = userBest.compareTo(BigDecimal.valueOf(passingThreshold)) >= 0;

            return SummaryTest.builder()
                    .title(title)
                    .maxScoreTest(maxScore)
                    .avgPercentTest(avgPercent)
                    .percentPassedAttempts(percentPassed)
                    .dynamics(dynamics)
                    .numberOfAttempts(numberOfAttempts)
                    .bestPercentTest(userBest)
                    .isPassed(isPassed)
                    .attempts(attemptsByTest.getOrDefault(testId, List.of()))
                    .build();
        }).toList();
    }
}