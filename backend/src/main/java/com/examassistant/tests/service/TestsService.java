package com.examassistant.tests.service;

import com.examassistant.common.exception.TestNotFoundException;
import com.examassistant.courses.CourseDTO;
import com.examassistant.courses.CourseService;
import com.examassistant.messaging.CreateTestRedisRequest;
import com.examassistant.messaging.Producer;
import com.examassistant.tests.DTO.TestsResponse;
import com.examassistant.tests.TestDTO;
import com.examassistant.tests.TestService;
import com.examassistant.tests.DTO.CreateTestRequest;
import com.examassistant.tests.DTO.TestFilter;
import com.examassistant.tests.entity.MaterialsTest;
import com.examassistant.tests.entity.MaterialsTestId;
import com.examassistant.tests.entity.Test;
import com.examassistant.common.enums.TestDifficulty;
import com.examassistant.tests.enums.TestStatus;
import com.examassistant.tests.mapper.TestMapper;
import com.examassistant.tests.repository.MaterialsTestRepository;
import com.examassistant.tests.repository.StudentAttemptRepository;
import com.examassistant.tests.repository.TestRepository;
import lombok.RequiredArgsConstructor;
import org.springframework.data.domain.Page;
import org.springframework.data.domain.Pageable;
import org.springframework.data.domain.Sort;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import java.time.OffsetDateTime;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.UUID;
import java.util.stream.Collectors;

@Service
@RequiredArgsConstructor
public class TestsService implements TestService {

    private final TestRepository testRepository;
    private final CourseService courseService;
    private final TestMapper testMapper;
    private final Producer redisProducer;
    private final MaterialsTestRepository materialsTestRepository;
    private final StudentAttemptRepository attemptRepository;

    private static final Set<String> ALLOWED_SORT_FIELDS = Set.of(
            "testId", "title", "statusTest", "difficulty", "courseId", "createdAt"
    );

    @Transactional
    public Test create(CreateTestRequest request, UUID userId) {
        CourseDTO course = courseService.getDTOById(request.getCourseId(), userId);

        Test test = Test.builder()
                .courseId(request.getCourseId())
                .title(request.getTitle())
                // Размер теста целиком выбирает ML-планировщик. Пока тест
                // готовится, в колонке 0; фактическое число вопросов записывает
                // CreateTestResultService по ответу ML.
                .amountQuestions("0")
                // CREATING: тест ещё готовит ML. Статус CREATED выставит
                // CreateTestResultService, когда придёт ответ с вопросами.
                .statusTest(TestStatus.CREATING)
                .difficulty(request.getDifficulty() == null ? TestDifficulty.MEDIUM : request.getDifficulty())
                .createdAt(OffsetDateTime.now())
                .build();

        Test saved = testRepository.save(test);
        saveMaterialsTest(saved.getTestId(), request.getMaterialIds());
        sendTestTask(saved, request.getMaterialIds());
        return saved;
    }

    @Override
    @Transactional(readOnly = true)
    public Test getById(UUID id, UUID userId) {
        Test test = testRepository.findById(id)
                .orElseThrow(() -> new TestNotFoundException(id.toString()));

        CourseDTO course = courseService.getDTOById(test.getCourseId(), userId);

        return test;
    }

    @Override
    @Transactional(readOnly = true)
    public TestDTO getDTOById(UUID id, UUID userId) {
        return testMapper.toDTO(getById(id, userId));
    }

    @Override
    @Transactional(readOnly = true)
    public Page<TestsResponse> search(TestFilter filter, Pageable pageable, UUID userId) {
        for (Sort.Order order : pageable.getSort()) {
            if (!ALLOWED_SORT_FIELDS.contains(order.getProperty())) {
                throw new IllegalArgumentException("Invalid sort parameter. Field '" + order.getProperty() + "' not found in entity Test");
            }
        }

        UUID courseId = filter != null ? filter.getCourseId() : null;
        TestStatus statusTest = filter != null ? filter.getStatusTest() : null;

        Page<Test> testsPage;
        if (courseId != null) {
            courseService.getDTOById(courseId, userId); // Проверка прав
            testsPage = testRepository.findByCourseIdAndStatusTest(courseId, statusTest, pageable);
        } else {
            testsPage = testRepository.findByCourseOwnerId(userId, statusTest, pageable);
        }

        if (testsPage.isEmpty()) {
            return Page.empty(pageable);
        }

        List<UUID> testIds = testsPage.getContent().stream()
                .map(Test::getTestId)
                .toList();

        List<Object[]> lastAttempts = attemptRepository.findLastAttemptsForTests(userId, testIds);

        Map<UUID, Object[]> attemptMap = lastAttempts.stream()
                .collect(Collectors.toMap(
                        row -> (UUID) row[0],
                        row -> new Object[] { row[1], row[2] }
                ));

        return testsPage.map(test -> {
            TestsResponse response = testMapper.toResponse(test);
            Object[] attemptData = attemptMap.get(test.getTestId());

            if (attemptData != null) {
                response.setLastAttemptId((UUID) attemptData[0]);

                Number gradeNum = (Number) attemptData[1];
                response.setLastGrade(gradeNum == null ? null : gradeNum.intValue());
            }

            return response;
        });
    }

    @Transactional
    public void delete(UUID id, UUID userId) {
        Test test = testRepository.findById(id)
                .orElseThrow(() -> new TestNotFoundException(id.toString()));

        CourseDTO course = courseService.getDTOById(test.getCourseId(), userId);

        testRepository.delete(test);
    }

    public void sendTestTask(Test test, List<UUID> materialIds){
        UUID taskId = UUID.randomUUID();
        CreateTestRedisRequest createTest = new CreateTestRedisRequest(
                taskId,
                test.getTestId(),
                materialIds,
                test.getTitle(),
                test.getDifficulty().getValue(),
                test.getCourseId()
        );
        redisProducer.publishCreateTest(createTest);
    }

    @Transactional
    public void saveMaterialsTest(UUID testId, List<UUID> materialIds){
        List<MaterialsTest> links = materialIds.stream()
                .map(matId -> new MaterialsTest(new MaterialsTestId(testId, matId)))
                .toList();

        materialsTestRepository.saveAll(links);
    }
}