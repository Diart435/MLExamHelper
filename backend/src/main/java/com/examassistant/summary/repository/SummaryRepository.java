package com.examassistant.summary.repository;

import com.examassistant.tests.entity.Test;
import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Query;
import org.springframework.data.repository.query.Param;

import java.util.List;
import java.util.UUID;

public interface SummaryRepository extends JpaRepository<Test, UUID> {

    // Запрос 1: Метрики по тестам
    @Query(value = """
        WITH TestStats AS (
            SELECT t.course_id, t.test_id, t.title,
                   COUNT(sa.attempt_id) AS total_attempts,
                   COUNT(sa.attempt_id) FILTER (WHERE sa.score_pct >= :passingThreshold) AS passed_attempts,
                   COALESCE(AVG(sa.score_pct), 0) AS avg_percent,
                   COALESCE(MAX(sa.score_pct), 0) AS best_percent,
                   COUNT(DISTINCT sa.user_id) AS unique_students,
                   COUNT(DISTINCT sa.user_id) FILTER (WHERE sa.score_pct >= :passingThreshold) AS unique_passed_students
            FROM tests t
            LEFT JOIN student_attempts sa ON t.test_id = sa.test_id AND sa.finished_at IS NOT NULL
            WHERE t.course_id IN (:courseIds)
            GROUP BY t.course_id, t.test_id, t.title
        ),
        UserStats AS (
            SELECT sa.test_id,
                   COALESCE(AVG(sa.score_pct), 0) AS user_avg,
                   COALESCE(MAX(sa.score_pct), 0) AS user_best,
                   COUNT(sa.attempt_id) AS user_attempts,
                   (SELECT score_pct - LAG(score_pct) OVER (ORDER BY finished_at) 
                    FROM student_attempts 
                    WHERE test_id = sa.test_id AND user_id = :userId AND finished_at IS NOT NULL 
                    ORDER BY finished_at DESC LIMIT 1) AS last_dynamics
            FROM student_attempts sa
            WHERE sa.user_id = :userId AND sa.finished_at IS NOT NULL
            GROUP BY sa.test_id
        )
        SELECT ts.course_id, ts.test_id, ts.title, ts.total_attempts, ts.avg_percent, ts.best_percent,
               COALESCE((ts.passed_attempts * 100.0 / NULLIF(ts.total_attempts, 0)), 0) AS success_rate,
               COALESCE((ts.unique_passed_students * 100.0 / NULLIF(ts.unique_students, 0)), 0) AS students_passed_rate,
               COALESCE(us.user_avg, 0) AS user_avg, COALESCE(us.user_best, 0) AS user_best,
               COALESCE(us.user_attempts, 0) AS user_attempts, COALESCE(us.last_dynamics, 0) AS last_dynamics
        FROM TestStats ts
        LEFT JOIN UserStats us ON ts.test_id = us.test_id
        """, nativeQuery = true)
    List<Object[]> findAllMetricsForCourses(@Param("courseIds") List<UUID> courseIds, @Param("userId") UUID userId, @Param("passingThreshold") double passingThreshold);

    // Запрос 2: Список попыток для тестов
    @Query(value = """
        SELECT sa.test_id, sa.attempt_id, sa.score_pct
        FROM student_attempts sa
        WHERE sa.test_id IN (:testIds) AND sa.user_id = :userId AND sa.finished_at IS NOT NULL
        ORDER BY sa.finished_at DESC
        """, nativeQuery = true)
    List<Object[]> findAttemptsForTests(@Param("testIds") List<UUID> testIds, @Param("userId") UUID userId);

    // Запрос 3: Вопросы для попыток
    @Query(value = """
        SELECT aa.attempt_id, tq.question_id, tq.text_question, aa.is_correct, aa.score,
               (SELECT COUNT(aa2.answer_id) FILTER (WHERE aa2.is_correct = false) * 100.0 / NULLIF(COUNT(aa2.answer_id), 0)
                FROM attempt_answers aa2 JOIN student_attempts sa2 ON aa2.attempt_id = sa2.attempt_id 
                WHERE aa2.question_id = tq.question_id) AS difficulty
        FROM attempt_answers aa
        JOIN test_questions tq ON aa.question_id = tq.question_id
        WHERE aa.attempt_id IN (:attemptIds)
        """, nativeQuery = true)
    List<Object[]> findQuestionsForAttempts(@Param("attemptIds") List<UUID> attemptIds);
}
