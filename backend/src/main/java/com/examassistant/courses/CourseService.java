package com.examassistant.courses;

import org.springframework.data.jpa.repository.Query;
import org.springframework.data.repository.query.Param;

import java.util.List;
import java.util.UUID;

public interface CourseService {
    CourseDTO getDTOById(UUID id, UUID userId);
    List<UUID> findAllCourseIds(@Param("userId") UUID userId);
}
