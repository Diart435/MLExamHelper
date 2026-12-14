package com.examassistant.tests.repository;

import org.junit.jupiter.api.Test;
import org.springframework.data.jpa.repository.Query;

import java.lang.reflect.Method;
import java.util.List;
import java.util.UUID;

import static org.assertj.core.api.Assertions.assertThat;

class StudentAttemptRepositoryTest {

    /**
     * TestsService читает строки как row[0] = testId, row[1] = attemptId,
     * row[2] = grade. Если проекция в запросе изменится, сервис упадёт с
     * ArrayIndexOutOfBoundsException прямо на GET /api/tests, поэтому состав
     * колонок фиксируем тестом.
     */
    @Test
    void findLastAttemptsForTests_projectsTestIdAttemptIdAndGrade() throws Exception {
        Method method = StudentAttemptRepository.class.getMethod(
                "findLastAttemptsForTests", UUID.class, List.class);
        Query query = method.getAnnotation(Query.class);

        assertThat(query).isNotNull();
        assertThat(query.nativeQuery()).isTrue();

        String sql = query.value();
        int from = sql.indexOf("FROM");
        String projection = sql.substring(sql.indexOf(")") + 1, from);

        assertThat(projection.split(","))
                .extracting(String::trim)
                .containsExactly("sa.test_id", "sa.attempt_id", "sa.grade");
    }
}
