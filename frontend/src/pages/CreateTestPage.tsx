import { useState, useEffect, useCallback } from 'react';
import { useParams, useNavigate } from 'react-router-dom';
import './CreateTestPage.css';

import apiClient from '../api/client';
import { testsApi } from '../api/tests';
import type { Difficulty } from '../api/tests';

/* ===================== ТИПЫ ===================== */

interface MaterialResponse {
  materialId: string;
  courseId: string;
  title: string;
  typeMaterial: string;
  statusMaterial: string;
  sourceUri: string;
  materialSize: number;
  createdAt: string;
}

interface MaterialPage {
  content: MaterialResponse[];
  totalElements: number;
  totalPages: number;
  number: number;
  size: number;
  first: boolean;
  last: boolean;
  empty: boolean;
}

interface MaterialUI {
  id: string;
  name: string;
  kind: 'PDF' | 'Текст' | 'Ссылка' | 'Документ';
  status: 'done' | 'progress' | 'error';
  selected: boolean;
}

const DIFFICULTY_OPTIONS: { value: Difficulty; label: string }[] = [
  { value: 'easy', label: 'Лёгкая' },
  { value: 'medium', label: 'Средняя' },
  { value: 'hard', label: 'Сложная' },
];

/* ===================== API МАТЕРИАЛОВ ===================== */

const materialsApi = {
  getByCourse: async (courseId: string, page = 0, size = 50): Promise<MaterialPage> => {
    const params = new URLSearchParams();
    params.set('courseId', courseId);
    params.set('page', String(page));
    params.set('size', String(size));
    params.set('sort', 'createdAt,desc');
    const res = await apiClient.get<MaterialPage>('/materials', { params });
    return res.data;
  },
};

// Бэкенд отдаёт имена enum: StatusMaterial = PROCESSING | READY | ERROR, TypeMaterial = PDF | DOCX
const mapMaterialToUI = (api: MaterialResponse): MaterialUI => {
  const kindMap: Record<string, MaterialUI['kind']> = {
    PDF: 'PDF', TEXT: 'Текст', LINK: 'Ссылка', DOCUMENT: 'Документ', DOCX: 'Документ',
  };
  const statusMap: Record<string, MaterialUI['status']> = {
    READY: 'done', DONE: 'done', PROCESSING: 'progress', QUEUED: 'progress', ERROR: 'error',
  };
  return {
    id: api.materialId,
    name: api.title,
    kind: kindMap[api.typeMaterial?.toUpperCase()] ?? 'Документ',
    status: statusMap[api.statusMaterial?.toUpperCase()] ?? 'progress',
    selected: false,
  };
};

/* ===================== КОМПОНЕНТ ===================== */

const CreateTestPage = () => {
  const { courseId } = useParams<{ courseId: string }>();
  const navigate = useNavigate();

  const [materials, setMaterials] = useState<MaterialUI[]>([]);
  const [loadingMat, setLoadingMat] = useState(true);
  const [testTitle, setTestTitle] = useState('');
  const [difficulty, setDifficulty] = useState<Difficulty>('medium');
  const [creating, setCreating] = useState(false);
  const [error, setError] = useState('');

  // Загрузка материалов (название курса берётся в CabinetLayout)
  const fetchData = useCallback(async () => {
    if (!courseId) {
      navigate('/courses');
      return;
    }

    try {
      setLoadingMat(true);
      const materialsData = await materialsApi.getByCourse(courseId);
      setMaterials(materialsData.content.map(mapMaterialToUI));
    } catch (err) {
      console.error('Failed to load data', err);
      setError('Не удалось загрузить данные курса');
    } finally {
      setLoadingMat(false);
    }
  }, [courseId, navigate]);

  useEffect(() => { fetchData(); }, [fetchData]);

  const toggleMaterial = (id: string) => {
    setMaterials((prev) => prev.map((m) => (m.id === id ? { ...m, selected: !m.selected } : m)));
  };

  const handleCreateTest = async () => {
    if (!courseId) return;

    if (!testTitle.trim()) {
      setError('Введите название теста');
      return;
    }

    const selectedMaterials = materials.filter((m) => m.selected && m.status === 'done');
    if (selectedMaterials.length === 0) {
      setError('Выберите хотя бы один обработанный материал');
      return;
    }

    setCreating(true);
    setError('');

    try {
      // Количество и типы вопросов выбирает ML, бэкенд принимает только курс, название, сложность и материалы.
      // Тест создаётся со статусом CREATING; готовность видна в списке тестов.
      await testsApi.create({
        courseId,
        title: testTitle.trim(),
        difficulty,
        materialIds: selectedMaterials.map((m) => m.id),
      });
      navigate('/tests');
    } catch (err: any) {
      console.error('Failed to create test', err);
      setError(err.response?.data?.message || 'Не удалось создать тест');
    } finally {
      setCreating(false);
    }
  };

  const handleCancel = () => {
    navigate('/tests');
  };

  const selectedCount = materials.filter((m) => m.selected).length;
  const doneCount = materials.filter((m) => m.status === 'done').length;

  return (
    <div className="create-test-page">
      <div className="create-test-content">
        {/* Левая колонка: Материалы */}
        <div className="materials-column">
          <div className="tabbed-section">
            <h2 className="panel-title tab-header">Материалы</h2>
            <div className="course-panel tabbed-panel">
              <div className="materials-counter">
                Выбрано {selectedCount} из {doneCount}
              </div>

              {loadingMat ? (
                <div className="skeleton-loader">Загрузка материалов…</div>
              ) : materials.length === 0 ? (
                <div className="empty-state">Нет материалов. Сначала загрузите материалы в курсе.</div>
              ) : (
                <div className="materials-list">
                  {materials.map((m) => (
                    <div key={m.id} className="material-row">
                      <label className="material-check">
                        <input
                          type="checkbox"
                          checked={m.selected}
                          onChange={() => toggleMaterial(m.id)}
                          disabled={m.status !== 'done'}
                        />
                        <span className="check-box">
                          {m.selected && <span className="check-mark">✓</span>}
                        </span>
                      </label>
                      <div className="material-body">
                        <p className="material-name">{m.name}</p>
                        <span className="material-type">{m.kind}</span>
                      </div>
                      <span className={`badge ${m.status}`}>
                        {m.status === 'done' && 'Обработан'}
                        {m.status === 'progress' && 'В процессе'}
                        {m.status === 'error' && 'Ошибка'}
                      </span>
                      {m.status === 'error' && (
                        <button className="retry-btn" type="button">Повторить</button>
                      )}
                    </div>
                  ))}
                </div>
              )}
            </div>
          </div>
        </div>

        {/* Правая колонка: Параметры */}
        <div className="params-column">
          <div className="tabbed-section">
            <h2 className="panel-title tab-header">Параметры</h2>
            <div className="course-panel tabbed-panel">
              <h3 className="params-title">Новый тест</h3>

              <div className="param-field">
                <label className="param-label" htmlFor="test-title">Название теста</label>
                <input
                  id="test-title"
                  type="text"
                  className="param-input"
                  placeholder='Например, "Транзакции и общие знания о Базах Данных"'
                  value={testTitle}
                  onChange={(e) => { setTestTitle(e.target.value); if (error) setError(''); }}
                />
              </div>

              <div className="param-field">
                <label className="param-label" htmlFor="test-difficulty">Сложность</label>
                <select
                  id="test-difficulty"
                  className="param-input"
                  value={difficulty}
                  onChange={(e) => setDifficulty(e.target.value as Difficulty)}
                >
                  {DIFFICULTY_OPTIONS.map((o) => (
                    <option key={o.value} value={o.value}>{o.label}</option>
                  ))}
                </select>
                <p style={{ margin: '8px 0 0', fontSize: 14, color: '#707071' }}>
                  Количество и типы вопросов подберёт ИИ по выбранным материалам.
                </p>
              </div>

              {error && <div className="error-message">{error}</div>}

              <div className="action-buttons">
                <button className="btn-cancel" onClick={handleCancel} disabled={creating}>
                  Отмена
                </button>
                <button className="btn-create" onClick={handleCreateTest} disabled={creating}>
                  {creating ? 'Создание...' : 'Создать тест'}
                </button>
              </div>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
};

export default CreateTestPage;
