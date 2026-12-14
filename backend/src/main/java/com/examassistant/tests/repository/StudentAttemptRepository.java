package com.examassistant.tests.repository;

import com.examassistant.tests.entity.StudentAttempt;
import jakarta.persistence.LockModeType;
import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Lock;
import org.springframework.data.jpa.repository.Query;
import org.springframework.data.repository.query.Param;

import java.util.List;
import java.util.Optional;
import java.util.UUID;

public interface StudentAttemptRepository extends JpaRepository<StudentAttempt, UUID> {
    @Lock(LockModeType.PESSIMISTIC_WRITE)
    @Query("SELECT a FROM StudentAttempt a WHERE a.attemptId = :attemptId")
    Optional<StudentAttempt> findByIdForUpdate(@Param("attemptId") UUID attemptId);

    @Query(value = """
    SELECT DISTINCT ON (sa.test_id) sa.test_id, sa.attempt_id, sa.grade 
    FROM student_attempts sa 
    WHERE sa.user_id = :userId 
      AND sa.test_id IN (:testIds) 
      AND sa.finished_at IS NOT NULL
    ORDER BY sa.test_id, sa.finished_at DESC
    """, nativeQuery = true)
    List<Object[]> findLastAttemptsForTests(@Param("userId") UUID userId, @Param("testIds") List<UUID> testIds);
}
