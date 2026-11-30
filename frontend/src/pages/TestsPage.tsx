import { useState, useMemo, useEffect, useCallback, type FormEvent } from 'react';
import './TestsPage.css';
import './TestsPageExtra.css';
import { useNavigate } from 'react-router-dom';

import { coursesApi } from '../api/courses';
import { testsApi, type TestListItem } from '../api/tests';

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
        setTests(await testsApi.listAll(courses));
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
  const hasCreating = tests.some((t) => t.status === 'CREATING');
  useEffect(() => {
    if (!hasCreating) return;
    const timer = window.setInterval(() => loadTests(true), 5000);
    return () => window.clearInterval(timer);
  }, [hasCreating, loadTests]);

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

      {error && <div className="page-error">{error}</div>}

      {/* Таблица тестов с ушком */}
      <div className="tabbed-section">
        <h2 className="panel-title tab-header">Все тесты</h2>

        <div className="course-panel tabbed-panel">
          <div className="table-head">
            <div className="col-name">Название</div>
            <div className="col-course">Курс</div>
            <div className="col-date">Дата</div>
            <div className="col-questions">Вопросов</div>
            <div className="col-grade">Оценка</div>
            <div className="col-status">Статус</div>
            <div className="col-actions">Действия</div>
          </div>

          <div className="table-body">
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
              filteredTests.map((test) => {
                const view = STATUS_VIEW[test.status] ?? { label: test.status, className: 'status-badge--progress' };
                const isReady = test.status === 'CREATED' || test.status === 'PASSED';

                return (
                  <div key={test.id} className="table-row">
                    <div className="col-name font-medium">{test.title}</div>
                    <div className="col-course">{test.courseName ?? '—'}</div>
                    <div className="col-date">{formatDate(test.createdAt)}</div>
                    <div className="col-questions">{test.questionCount ?? '—'}</div>

                    <div className="col-grade">
                      {test.lastGrade != null ? (
                        <span className="grade-badge">{test.lastGrade}</span>
                      ) : (
                        <span className="grade-badge grade-badge--empty">-</span>
                      )}
                    </div>

                    <div className="col-status">
                      <span className={`status-badge ${view.className}`}>{view.label}</span>
                    </div>

                    <div className="col-actions">
                      {isReady && (
                        <button className="action-btn" onClick={() => navigate(`/tests/${test.id}/take`)}>
                          Пройти
                        </button>
                      )}
                      {test.lastAttemptId && (
                        <button className="action-btn" onClick={() => navigate(`/attempts/${test.lastAttemptId}/review`)}>
                          Разбор
                        </button>
                      )}
                      {test.status === 'CREATING' ? (
                        <span className="row-hint">Генерируем вопросы…</span>
                      ) : (
                        <button className="action-btn" onClick={() => handleDelete(test)}>Удалить</button>
                      )}
                    </div>
                  </div>
                );
              })
            )}
          </div>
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
