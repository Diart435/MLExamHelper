package com.examassistant.tests.repository;

import com.examassistant.tests.entity.Question;
import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Query;
import org.springframework.data.repository.query.Param;
import org.springframework.stereotype.Repository;

import java.util.List;
import java.util.UUID;

@Repository
public interface QuestionRepository extends JpaRepository<Question, UUID> {
    List<Question> findByTestIdOrderByQuestionOrderAsc(UUID testId);

    @Query(value = "SELECT COUNT(*) FROM test_questions WHERE test_id = :testId", nativeQuery = true)
    Long findMaxScoreByTestId(@Param("testId") UUID testId);
}
