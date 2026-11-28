import { useEffect, useState } from 'react';
import { useNavigate, useOutletContext, useParams } from 'react-router-dom';
import {
  testsApi, draftStore, testStatusMessage, TYPE_LABEL, DIFFICULTY_LABEL, LETTERS,
  type TestData, type TestQuestion, type AnswerValue, type Answers,
} from '../api/tests';
import './TestQuestionPage.css';

/* ===================== ВСПОМОГАТЕЛЬНОЕ ===================== */
const OPEN_ANSWER_MAX = 30;

/* ===================== КОМПОНЕНТ ===================== */
// Экран прохождения: вопрос + компоненты ответа для каждого типа
// (open_answer / single_choice / multi_choice).
// Навигация по вопросам и подтверждение сдачи — отдельная задача.
const TestQuestionPage = () => {
  const { testId } = useParams<{ testId: string }>();
  const navigate = useNavigate();

  // CabinetLayout отдаёт setTestSubtitle через <Outlet context=... />
  const outlet = useOutletContext<{ setTestSubtitle?: (s: string) => void } | undefined>();
  const setTestSubtitle = outlet?.setTestSubtitle;

  const [test, setTest] = useState<TestData | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [answers, setAnswers] = useState<Answers>({});

  useEffect(() => {
    if (!testId) {
      navigate('/tests');
      return;
    }
    let cancelled = false;
    setLoading(true);
    testsApi
      .getTest(testId)
      .then((data) => {
        if (cancelled) return;
        const draft = draftStore.load(testId, data.questions.map((q) => q.id));
        setAnswers(draft.answers);
        setTest(data);
      })
      .catch(() => { if (!cancelled) setError('Не удалось загрузить тест'); })
      .finally(() => { if (!cancelled) setLoading(false); });
    return () => { cancelled = true; };
  }, [testId, navigate]);

  // Подзаголовок «Тест по всему курсу · Базы данных» в шапке кабинета
  useEffect(() => {
    if (!test || !setTestSubtitle) return;
    setTestSubtitle([test.title, test.courseName].filter(Boolean).join(' · '));
    return () => setTestSubtitle('');
  }, [test, setTestSubtitle]);

  // Ответы лежат в localStorage и переживают обновление страницы.
  // Отметки вопросов (marked) появятся вместе с задачей про навигацию.
  useEffect(() => {
    if (!test || !testId) return;
    draftStore.save(testId, { answers, marked: [] });
  }, [test, testId, answers]);

  const questions = test?.questions ?? [];
  const total = questions.length;
  // Пока показываем первый вопрос; переключение добавит задача про навигацию
  const question = questions[0];

  /* ---------- ответы ---------- */
  const setAnswer = (q: TestQuestion, value: AnswerValue) => {
    setAnswers((prev) => ({ ...prev, [q.id]: value }));
  };

  const toggleOption = (q: TestQuestion, optionId: string) => {
    if (q.type === 'single_choice') {
      setAnswer(q, [optionId]);
      return;
    }
    const current = (answers[q.id] as string[] | undefined) ?? [];
    setAnswer(q, current.includes(optionId) ? current.filter((id) => id !== optionId) : [...current, optionId]);
  };

  // Короткий ответ: пробелы по краям обрезаем, когда поле теряет фокус или по Enter
  const setOpenDraft = (q: TestQuestion, value: string) => {
    setAnswers((prev) => ({ ...prev, [q.id]: value }));
  };

  const commitOpen = (q: TestQuestion) => {
    const raw = answers[q.id];
    if (typeof raw !== 'string') return;
    const trimmed = raw.trim();
    if (trimmed !== raw) setOpenDraft(q, trimmed);
  };

  /* ---------- состояния загрузки ---------- */
  if (loading) {
    return <div className="tq-page"><div className="tq-state">Загрузка теста…</div></div>;
  }

  // Проходить можно только готовый тест (CREATED); пока ML генерирует вопросы, их нет
  if (!test || !question || (test.status && test.status !== 'CREATED')) {
    return (
      <div className="tq-page">
        <div className="tq-state">
          {error || (test?.status && test.status !== 'CREATED' ? testStatusMessage(test.status) : 'В этом тесте нет вопросов')}
          <button className="tq-btn tq-btn--ghost" type="button" onClick={() => navigate('/tests')}>
            К списку тестов
          </button>
        </div>
      </div>
    );
  }

  /* ---------- блоки ответа по типу вопроса ---------- */
  const renderAnswer = () => {
    if (question.type === 'open_answer') {
      const value = (answers[question.id] as string | undefined) ?? '';
      return (
        <div className="tq-open">
          <label className="tq-open-label" htmlFor="tq-open-input">Ваш ответ</label>
          <input
            id="tq-open-input"
            className="tq-open-input"
            type="text"
            autoComplete="off"
            maxLength={OPEN_ANSWER_MAX}
            value={value}
            onChange={(e) => setOpenDraft(question, e.target.value)}
            onBlur={() => commitOpen(question)}
            onKeyDown={(e) => {
              if (e.key !== 'Enter') return;
              e.preventDefault();
              commitOpen(question);
            }}
          />
          <div className="tq-open-meta">
            <span>Регистр не учитывается · Пробелы по краям удаляются</span>
            <span>{value.length} / {OPEN_ANSWER_MAX}</span>
          </div>
        </div>
      );
    }

    const isMulti = question.type === 'multi_choice';
    const selected = (answers[question.id] as string[] | undefined) ?? [];
    return (
      <div
        className="tq-options"
        role={isMulti ? 'group' : 'radiogroup'}
        aria-label="Варианты ответа"
      >
        {question.options?.map((opt, i) => {
          const isSelected = selected.includes(opt.id);
          return (
            <button
              key={opt.id}
              type="button"
              role={isMulti ? 'checkbox' : 'radio'}
              aria-checked={isSelected}
              className={`tq-option${isSelected ? ' is-selected' : ''}`}
              onClick={() => toggleOption(question, opt.id)}
            >
              <span className="tq-option-letter">{LETTERS[i]}</span>
              <span className="tq-option-text">{opt.text}</span>
              <span className={`tq-option-mark ${isMulti ? 'tq-option-mark--check' : 'tq-option-mark--radio'}`} />
            </button>
          );
        })}
      </div>
    );
  };

  const hint =
    question.type === 'multi_choice' ? 'Выберите все верные варианты'
    : question.type === 'open_answer' ? 'Введите одно слово или число'
    : '';

  return (
    <div className="tq-page">
      <div className="tq-grid">
        {/* ===== Вопрос ===== */}
        <section className="tq-section">
          <h2 className="tq-tab">Вопрос 1 из {total}</h2>
          <div className="tq-panel tq-panel--question">
            <div className="tq-chips">
              {question.topic && <span className="tq-chip tq-chip--topic">{question.topic}</span>}
              {question.difficulty && <span className="tq-chip">{DIFFICULTY_LABEL[question.difficulty]}</span>}
              <span className="tq-chip tq-chip--type">{TYPE_LABEL[question.type]}</span>
            </div>
            <h3 className="tq-question-text">{question.text}</h3>
            {hint && <p className="tq-hint">{hint}</p>}
            {renderAnswer()}
          </div>
        </section>
      </div>
    </div>
  );
};

export default TestQuestionPage;