import { useState, useMemo, useEffect, useCallback, type FormEvent } from 'react';
import './TestsPage.css';
import './TestsPageExtra.css';
import { useNavigate } from 'react-router-dom';

import { coursesApi } from '../api/courses';
import {
  testsApi, savedAttemptStore, draftStore, DIFFICULTY_LABEL, type TestListItem,
} from '../api/tests';
import apiClient from '../api/client';

/* ===================== ВСПОМОГАТЕЛЬНОЕ ===================== */

interface CourseOption {
  id: string;
  title: string;
}

// Статусы теста на бэкенде: CREATING → CREATED → (PASSED) / ERROR
const STATUS_VIEW: Record<string, { label: string; className: string }> = {
  CREATING: { label: 'Создаётся', className: 'status-badge--progress' },
  CREATED: { label: 'Готов', className: 'status-badge--done' },
  PASSED: { label: 'Завершён', className: 'status-badge--done' },
  ERROR: { label: 'Ошибка', className: 'status-badge--error' },
};

const formatDate = (iso?: string): string => {
  if (!iso) return '—';
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? '—' : d.toLocaleDateString('ru-RU', { day: '2-digit', month: '2-digit' });
};

/* ===================== МОДАЛКА «НОВЫЙ ТЕСТ» ===================== */

interface CreateTestModalProps {
  isOpen: boolean;
  onClose: () => void;
  onCreate: (data: { courseId: string; courseName: string }) => void;
  courses: CourseOption[];
}

const CreateTestModal = ({ isOpen, onClose, onCreate, courses }: CreateTestModalProps) => {
  const [selectedCourseId, setSelectedCourseId] = useState('');
  const [error, setError] = useState('');

  useEffect(() => {
    if (isOpen) {
      setSelectedCourseId('');
      setError('');
    }
  }, [isOpen]);

  if (!isOpen) return null;

  const handleSubmit = (e: FormEvent) => {
    e.preventDefault();
    if (!selectedCourseId) {
      setError('Пожалуйста, выберите курс из списка');
      return;
    }
    const course = courses.find((c) => c.id === selectedCourseId);
    if (course) {
      onCreate({ courseId: course.id, courseName: course.title });
    }
  };

  return (
    <div className="modal-overlay is-open" onMouseDown={(e) => { if (e.target === e.currentTarget) onClose(); }}>
      <div className="modal-card" onMouseDown={(e) => e.stopPropagation()}>
        <button className="modal-close" type="button" onClick={onClose}>×</button>
        <h2 className="modal-title">Новый тест</h2>

        <form onSubmit={handleSubmit} noValidate>
          <div className="modal-field">
            <label className="modal-label">Выберите курс</label>

            {courses.length === 0 ? (
              <div className="modal-error" style={{ marginBottom: '10px' }}>
                У вас пока нет созданных курсов. Сначала создайте курс.
              </div>
            ) : (
              <select
                className="modal-input"
                value={selectedCourseId}
                onChange={(e) => { setSelectedCourseId(e.target.value); if (error) setError(''); }}
                autoFocus
                style={{ cursor: 'pointer' }}
              >
                <option value="" disabled>— Выберите курс из списка —</option>
                {courses.map((course) => (
                  <option key={course.id} value={course.id}>{course.title}</option>
                ))}
              </select>
            )}

            {error && <span className="modal-error">{error}</span>}
          </div>

          <div className="modal-actions">
            <button className="modal-btn modal-btn-cancel" type="button" onClick={onClose}>Отмена</button>
            <button className="modal-btn modal-btn-create" type="submit" disabled={courses.length === 0}>
              Перейти к созданию
            </button>
          </div>
        </form>
      </div>
    </div>
  );
};

/* ===================== ГЛАВНЫЙ КОМПОНЕНТ ===================== */

const TestsPage = () => {
  const navigate = useNavigate();

  const [searchQuery, setSearchQuery] = useState('');
  const [selectedCourse, setSelectedCourse] = useState('all');
  const [selectedGrade, setSelectedGrade] = useState('all');
  const [isModalOpen, setIsModalOpen] = useState(false);

  const [courses, setCourses] = useState<CourseOption[] | null>(null); // null — ещё грузятся
  const [tests, setTests] = useState<TestListItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');

  // 1. Курсы (для модалки и для названий курсов в таблице)
  useEffect(() => {
    coursesApi
      .getAll({ page: 0, size: 100 })
      .then((response) => setCourses(response.content.map((c) => ({ id: c.courseId, title: c.title }))))
      .catch((err) => {
        console.error('Не удалось загрузить список курсов:', err);
        setCourses([]);
      });
  }, []);

  // 2. Тесты
 const loadTests = useCallback(
    async (silent = false) => {
      if (courses === null) return;
      try {
        const allTests = await testsApi.listAll(courses);

        // 1) Подмешиваем сохранённые attemptId/grade (бэкенд их не отдаёт)
        const enriched = allTests.map((t) => {
          if (t.lastGrade != null && t.lastAttemptId) return t; // значения бэкенда в приоритете
          const saved = savedAttemptStore.load(t.id);
          if (!saved) return t;
          return {
            ...t,
            lastAttemptId: t.lastAttemptId ?? saved.attemptId,
            lastGrade: t.lastGrade ?? saved.grade,
          };
        });

        // 2) Догружаем оценку с сервера, если attemptId есть, а grade ещё нет
        const withGrades = await Promise.all(
          enriched.map(async (t) => {
            if (t.lastGrade != null || !t.lastAttemptId) return t;
            try {
              const attempt = (
                await apiClient.get<{ finishedAt: string | null; grade: number | null }>(
                  `/attempts/${t.lastAttemptId}`,
                )
              ).data;
              if (attempt.finishedAt != null && attempt.grade != null) {
                savedAttemptStore.save({
                  testId: t.id,
                  attemptId: t.lastAttemptId,
                  grade: attempt.grade,
                  savedAt: Date.now(),
                });
                return { ...t, lastGrade: attempt.grade };
              }
            } catch {
              /* попытка ещё недоступна — оставляем как есть */
            }
            return t;
          }),
        );

        setTests(withGrades);
        setError('');
      } catch (err) {
        console.error('Не удалось загрузить тесты:', err);
        if (!silent) setError('Не удалось загрузить тесты');
      } finally {
        setLoading(false);
      }
    },
    [courses],
  );

  useEffect(() => { loadTests(); }, [loadTests]);

  // Пока ML генерирует вопросы, обновляем список каждые 5 секунд
  const hasPending = tests.some((t) => {
    if (t.status === 'CREATING') return true;
    if (t.lastAttemptId == null || t.lastGrade != null) return false;
    const saved = savedAttemptStore.load(t.id);
    return saved != null && Date.now() - saved.savedAt < 10 * 60 * 1000; // не поллим вечно
  });
  useEffect(() => {
    if (!hasPending) return;
    const timer = window.setInterval(() => loadTests(true), 5000);
    return () => window.clearInterval(timer);
  }, [hasPending, loadTests]);

  const handleDelete = async (test: TestListItem) => {
    if (!window.confirm(`Удалить тест «${test.title}»?`)) return;
    try {
      await testsApi.remove(test.id);
      setTests((prev) => prev.filter((t) => t.id !== test.id));
    } catch (err) {
      console.error('Не удалось удалить тест:', err);
      setError('Не удалось удалить тест');
    }
  };

  const handleCreateTest = (data: { courseId: string; courseName: string }) => {
    navigate(`/courses/${data.courseId}/tests/create`);
  };

  const filteredTests = useMemo(() => {
    return tests.filter((test) => {
      const matchSearch = test.title.toLowerCase().includes(searchQuery.toLowerCase());
      const matchCourse = selectedCourse === 'all' || test.courseName === selectedCourse;
      const matchGrade = selectedGrade === 'all' || String(test.lastGrade ?? '') === selectedGrade;
      return matchSearch && matchCourse && matchGrade;
    });
  }, [tests, searchQuery, selectedCourse, selectedGrade]);

  const uniqueCourses = useMemo(
    () => Array.from(new Set(tests.map((t) => t.courseName).filter((n): n is string => !!n))),
    [tests],
  );

  return (
    <div className="tests-page">
      {/* Панель фильтров */}
      <div className="filters-bar">
        <select className="filter-select" value={selectedCourse} onChange={(e) => setSelectedCourse(e.target.value)}>
          <option value="all">Все курсы</option>
          {uniqueCourses.map((course) => (
            <option key={course} value={course}>{course}</option>
          ))}
        </select>

        <select className="filter-select filter-select--purple" value={selectedGrade} onChange={(e) => setSelectedGrade(e.target.value)}>
          <option value="all">Все оценки</option>
          <option value="5">5</option>
          <option value="4">4</option>
          <option value="3">3</option>
          <option value="2">2</option>
        </select>

        <div className="grade-filters">
          {[5, 4, 3, 2].map((g) => (
            <button
              key={g}
              className={`grade-btn ${selectedGrade === String(g) ? 'active' : ''}`}
              onClick={() => setSelectedGrade(selectedGrade === String(g) ? 'all' : String(g))}
            >
              {g}
            </button>
          ))}
        </div>

        <input
          type="text"
          className="search-input"
          placeholder="Поиск по названию"
          value={searchQuery}
          onChange={(e) => setSearchQuery(e.target.value)}
        />

        <button className="btn-create-test" onClick={() => setIsModalOpen(true)}>
          + Создать тест
        </button>
      </div>

      {/* Карточки тестов */}
      <div className="tabbed-section">
        <h2 className="panel-title tab-header">Все тесты</h2>

        <div className="course-panel tabbed-panel">
          {loading ? (
            <div className="empty-state">Загрузка тестов…</div>
          ) : error ? (
            <div className="empty-state" style={{ color: '#e64646' }}>
              <p>{error}</p>
              <button onClick={() => loadTests()} className="btn-create-test" style={{ marginTop: '10px' }}>
                Повторить
              </button>
            </div>
          ) : filteredTests.length === 0 ? (
            <div className="empty-state">Тесты не найдены</div>
          ) : (
            <div className="tests-grid">
              {filteredTests.map((test) => {
                const view = STATUS_VIEW[test.status] ?? { label: test.status, className: 'status-badge--progress' };
                const isReady = test.status === 'CREATED' || test.status === 'PASSED';
                const hasDraft = isReady && draftStore.hasMeaningfulDraft(test.id);
                const difficulty = test.difficulty ? DIFFICULTY_LABEL[test.difficulty] : null;

                const startTest = (fresh = false) => {
                  if (fresh) draftStore.clear(test.id);
                  navigate(`/tests/${test.id}/take`);
                };

                return (
                  <article key={test.id} className={`test-card${hasDraft ? ' test-card--draft' : ''}`}>
                    <div className="test-card__header">
                      <div className="test-card__titles">
                        <h3 className="test-card__title">{test.title}</h3>
                        <p className="test-card__course">{test.courseName || 'Без курса'}</p>
                      </div>
                      <span className={`status-badge ${view.className}`}>{view.label}</span>
                    </div>

                    <div className="test-card__meta">
                      <span className="test-card__meta-item" title="Дата создания">
                        {formatDate(test.createdAt)}
                      </span>
                      <span className="test-card__meta-item">
                        {test.questionCount ?? '—'} вопр.
                      </span>
                      {difficulty && <span className="test-card__meta-item">{difficulty}</span>}
                    </div>

                    <div className="test-card__grades">
                      <div className="test-card__grade">
                        <span className="test-card__grade-label">Оценка</span>
                        {test.lastGrade != null ? (
                          <span className="grade-badge">{test.lastGrade}</span>
                        ) : (
                          <span className="grade-badge grade-badge--empty">—</span>
                        )}
                      </div>
                      {hasDraft && <span className="test-card__draft-badge">Черновик сохранён</span>}
                    </div>

                    <div className="test-card__actions">
                      {isReady ? (
                        hasDraft ? (
                          <>
                            <button
                              className="test-card__btn test-card__btn--primary"
                              onClick={() => startTest(false)}
                            >
                              Продолжить
                            </button>
                            <button
                              className="test-card__btn test-card__btn--ghost"
                              onClick={() => startTest(true)}
                            >
                              Начать заново
                            </button>
                          </>
                        ) : (
                          <button
                            className="test-card__btn test-card__btn--primary"
                            onClick={() => startTest(false)}
                          >
                            Начать
                          </button>
                        )
                      ) : test.status === 'CREATING' ? (
                        <span className="test-card__hint">Генерируем вопросы…</span>
                      ) : (
                        <span className="test-card__hint">Прохождение недоступно</span>
                      )}

                      {test.lastAttemptId && (
                        <button
                          className="test-card__btn test-card__btn--ghost"
                          onClick={() => navigate(`/attempts/${test.lastAttemptId}/review`)}
                        >
                          Разбор
                        </button>
                      )}

                      {test.status !== 'CREATING' && (
                        <button
                          className="test-card__btn test-card__btn--danger"
                          onClick={() => handleDelete(test)}
                        >
                          Удалить
                        </button>
                      )}
                    </div>
                  </article>
                );
              })}
            </div>
          )}
        </div>
      </div>

      <CreateTestModal
        isOpen={isModalOpen}
        onClose={() => setIsModalOpen(false)}
        onCreate={handleCreateTest}
        courses={courses ?? []}
      />
    </div>
  );
};

export default TestsPage;
