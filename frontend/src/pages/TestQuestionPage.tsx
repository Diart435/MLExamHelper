import { useEffect, useMemo, useState } from 'react';
import { useNavigate, useOutletContext, useParams } from 'react-router-dom';
import {
  testsApi, draftStore, testStatusMessage, TYPE_LABEL, DIFFICULTY_LABEL, LETTERS,
  type TestData, type TestQuestion, type AnswerValue, type Answers,
  savedAttemptStore, attemptTimeStore,
} from '../api/tests';
import { useQuestionIndex } from '../utils/useQuestionIndex';
import './TestQuestionPage.css';

/* ===================== ВСПОМОГАТЕЛЬНОЕ ===================== */

const OPEN_ANSWER_MAX = 140;

const isAnswered = (value: AnswerValue | undefined): boolean =>
  Array.isArray(value) ? value.length > 0 : typeof value === 'string' && value.trim() !== '';

/* ===================== КОМПОНЕНТ ===================== */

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
  const [marked, setMarked] = useState<Set<string>>(new Set());
  const [confirmOpen, setConfirmOpen] = useState(false);
  const [finishing, setFinishing] = useState(false);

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
        attemptTimeStore.begin(testId); // старт замера времени для страницы итогов
        const draft = draftStore.load(testId, data.questions.map((q) => q.id));
        setAnswers(draft.answers);
        setMarked(new Set(draft.marked));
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

  // Бэкенд принимает ответы одним запросом в конце, поэтому пока тест идёт,
  // ответы лежат в localStorage (переживают обновление и «Сохранить и выйти»).
  useEffect(() => {
    if (!test || !testId) return;
    draftStore.save(testId, { answers, marked: [...marked] });
  }, [test, testId, answers, marked]);

  const questions = test?.questions ?? [];
  const total = questions.length;
  const [index, goTo] = useQuestionIndex(total);
  const question = questions[index];

  const answeredCount = useMemo(
    () => questions.filter((q) => isAnswered(answers[q.id])).length,
    [questions, answers],
  );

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

  const toggleMark = (q: TestQuestion) => {
    setMarked((prev) => {
      const next = new Set(prev);
      if (next.has(q.id)) next.delete(q.id);
      else next.add(q.id);
      return next;
    });
  };

  // Короткий ответ: пробелы по краям обрезаем, когда поле теряет фокус
  // (в т.ч. при клике на «Далее») или по Enter.
  const setOpenDraft = (q: TestQuestion, value: string) => {
    setAnswers((prev) => ({ ...prev, [q.id]: value }));
  };

  const commitOpen = (q: TestQuestion) => {
    const raw = answers[q.id];
    if (typeof raw !== 'string') return;
    const trimmed = raw.trim();
    if (trimmed !== raw) setOpenDraft(q, trimmed);
  };

  /* ---------- завершение ---------- */

  const handleFinish = async () => {
    if (!testId || !test) return;
    setFinishing(true);
    try {
      // Гарантируем, что в финальный payload тоже уходят обрезанные ответы
      const finalAnswers: Answers = Object.fromEntries(
        Object.entries(answers).map(([id, v]) => [id, typeof v === 'string' ? v.trim() : v]),
      );
      const attemptId = await testsApi.submitAttempt(test, finalAnswers);
      savedAttemptStore.save({
        testId: test.id,
        attemptId,
        grade: null, // пока не знаем, догрузим позже
        savedAt: Date.now(),
      });
      draftStore.clear(testId);
      // Проверка асинхронная: страница итогов сама дождётся результата
      navigate(`/attempts/${attemptId}/results`, { replace: true });
    } catch (err) {
      console.error('Не удалось завершить тест', err);
      setError('Не удалось завершить тест. Попробуйте ещё раз.');
      setConfirmOpen(false);
    } finally {
      setFinishing(false);
    }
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
              goTo(index + 1);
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

  const isMarked = marked.has(question.id);
  const unanswered = total - answeredCount;

  return (
    <div className="tq-page">
      <div className="tq-grid">
        {/* ===== Вопрос ===== */}
        <section className="tq-section">
          <h2 className="tq-tab">Вопрос {index + 1} из {total}</h2>
          <div className="tq-panel tq-panel--question">
            <div className="tq-chips">
              {question.topic && <span className="tq-chip tq-chip--topic">{question.topic}</span>}
              {question.difficulty && <span className="tq-chip">{DIFFICULTY_LABEL[question.difficulty]}</span>}
              <span className="tq-chip tq-chip--type">{TYPE_LABEL[question.type]}</span>
            </div>

            <div className="tq-progress" role="progressbar" aria-valuemin={0} aria-valuemax={total} aria-valuenow={index + 1}>
              <div className="tq-progress-fill" style={{ width: `${((index + 1) / total) * 100}%` }} />
            </div>

            <h3 className="tq-question-text">{question.text}</h3>
            {hint && <p className="tq-hint">{hint}</p>}

            {renderAnswer()}

            <div className="tq-footer">
              <button
                className="tq-btn tq-btn--ghost"
                type="button"
                disabled={index === 0}
                onClick={() => goTo(index - 1)}
              >
                ← Назад
              </button>
              <button
                className={`tq-btn tq-btn--mark${isMarked ? ' is-active' : ''}`}
                type="button"
                onClick={() => toggleMark(question)}
              >
                {isMarked ? 'Снять отметку' : 'Отметить вопрос'}
              </button>
              <button
                className="tq-btn tq-btn--dark"
                type="button"
                disabled={index === total - 1}
                onClick={() => goTo(index + 1)}
              >
                Далее →
              </button>
            </div>
          </div>
        </section>

        {/* ===== Навигация ===== */}
        <aside className="tq-section">
          <h2 className="tq-tab">Навигация</h2>
          <div className="tq-panel tq-panel--nav">
            <div className="tq-nav-grid">
              {questions.map((q, i) => {
                const state =
                  i === index ? ' is-current'
                  : marked.has(q.id) ? ' is-marked'
                  : isAnswered(answers[q.id]) ? ' is-answered'
                  : '';
                return (
                  <button
                    key={q.id}
                    type="button"
                    className={`tq-nav-cell${state}`}
                    aria-label={`Вопрос ${i + 1}`}
                    aria-current={i === index ? 'step' : undefined}
                    onClick={() => goTo(i)}
                  >
                    {i + 1}
                  </button>
                );
              })}
            </div>

            <ul className="tq-legend">
              <li><i className="tq-dot tq-dot--answered" />отвечено</li>
              <li><i className="tq-dot tq-dot--marked" />отмечено</li>
              <li><i className="tq-dot" />без ответа</li>
              <li><i className="tq-dot tq-dot--current" />текущий</li>
            </ul>

            <p className="tq-counter">Отвечено: {answeredCount} из {total}</p>

            {error && <p className="tq-error">{error}</p>}

            <div className="tq-nav-actions">
              <button className="tq-btn tq-btn--ghost tq-btn--block" type="button" onClick={() => navigate('/tests')}>
                Сохранить и выйти
              </button>
              <button className="tq-btn tq-btn--dark tq-btn--block" type="button" onClick={() => setConfirmOpen(true)}>
                Завершить тест
              </button>
            </div>
          </div>
        </aside>
      </div>

      {/* ===== Подтверждение завершения ===== */}
      {confirmOpen && (
        <div
          className="tq-modal-overlay"
          onMouseDown={(e) => { if (e.target === e.currentTarget && !finishing) setConfirmOpen(false); }}
        >
          <div className="tq-modal" role="dialog" aria-modal="true" aria-labelledby="tq-modal-title">
            <h2 className="tq-modal-title" id="tq-modal-title">Завершить тест?</h2>
            <p className="tq-modal-text">
              {unanswered > 0
                ? `Без ответа осталось вопросов: ${unanswered}. После завершения изменить ответы будет нельзя.`
                : 'Вы ответили на все вопросы. После завершения изменить ответы будет нельзя.'}
            </p>
            <div className="tq-modal-actions">
              <button className="tq-btn tq-btn--ghost" type="button" disabled={finishing} onClick={() => setConfirmOpen(false)}>
                Вернуться к тесту
              </button>
              <button className="tq-btn tq-btn--dark" type="button" disabled={finishing} onClick={handleFinish}>
                {finishing ? 'Завершение…' : 'Завершить'}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
};

export default TestQuestionPage;
