import { useEffect, useMemo, useState } from 'react';
import { useNavigate, useOutletContext, useParams } from 'react-router-dom';
import {
  testsApi, TYPE_LABEL, DIFFICULTY_LABEL, LETTERS,
  type ReviewData, type ReviewQuestion, type ReviewStatus,
  savedAttemptStore,
} from '../api/tests';
import { useQuestionIndex } from '../utils/useQuestionIndex';
import './TestQuestionPage.css'; // общий каркас: вкладки, панели, чипы, кнопки, сетка навигации
import './TestReviewPage.css';

/* ===================== ВСПОМОГАТЕЛЬНОЕ ===================== */

const STATUS_LABEL: Record<ReviewStatus, string> = {
  correct: '✓ Верно',
  wrong: '✗ Неверно',
  partial: '~ Частично верно',
};

type OptionState = 'right' | 'wrong' | 'key' | 'missed' | 'neutral';

const optionState = (picked: boolean, isRight: boolean, isMulti: boolean): OptionState =>
  picked ? (isRight ? 'right' : 'wrong') : isRight ? (isMulti ? 'missed' : 'key') : 'neutral';

const optionTag = (s: OptionState, isMulti: boolean): string =>
  ({
    right: 'Верно',
    wrong: isMulti ? 'Лишний' : 'Ваш ответ',
    key: 'Верный ответ',
    missed: 'Пропущен',
    neutral: '',
  })[s];

const extraLabel = (n: number): string => {
  const mod10 = n % 10;
  const mod100 = n % 100;
  if (mod10 === 1 && mod100 !== 11) return 'лишний вариант';
  if (mod10 >= 2 && mod10 <= 4 && (mod100 < 12 || mod100 > 14)) return 'лишних варианта';
  return 'лишних вариантов';
};

const Mark = ({ kind }: { kind: 'ok' | 'bad' | 'missed' }) => (
  <span className={`tqr-icon tqr-icon--${kind}`} aria-hidden="true">
    {kind === 'ok' ? '✓' : kind === 'bad' ? '✕' : ''}
  </span>
);

/* ===================== КОМПОНЕНТ ===================== */

// Проверка попытки асинхронная: опрашиваем, пока бэкенд не закончит
const POLL_MS = 2000;
const MAX_POLLS = 45; // ~90 секунд

const TestReviewPage = () => {
  const { attemptId } = useParams<{ attemptId: string }>();
  const navigate = useNavigate();

  const outlet = useOutletContext<{ setTestSubtitle?: (s: string) => void } | null>();
  const setTestSubtitle = outlet?.setTestSubtitle;

  const [review, setReview] = useState<ReviewData | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');

  const questions = review?.questions ?? [];
  const total = questions.length;
  const [index, goTo] = useQuestionIndex(total);
  const question: ReviewQuestion | undefined = questions[index];

  useEffect(() => {
    if (!attemptId) {
      navigate('/tests');
      return;
    }
    let cancelled = false;
    let timer: number | undefined;
    let polls = 0;

    const poll = async () => {
      try {
        const data = await testsApi.getReview(attemptId);
        if (cancelled) return;
        if (data) {
          savedAttemptStore.save({
            testId: data.testId,
            attemptId: data.id,
            grade: data.grade,
            savedAt: Date.now(),
          });
          setReview(data);
          setLoading(false);
        } else if (++polls >= MAX_POLLS) {
          setError('Проверка занимает дольше обычного. Откройте разбор чуть позже.');
          setLoading(false);
        } else {
          timer = window.setTimeout(poll, POLL_MS);
        }
      } catch {
        if (cancelled) return;
        setError('Не удалось загрузить разбор.');
        setLoading(false);
      }
    };

    poll();
    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
  }, [attemptId, navigate]);

  useEffect(() => {
    if (!review || !setTestSubtitle) return;
    setTestSubtitle(`Разбор теста · ${review.courseName || review.title}`);
    return () => setTestSubtitle('');
  }, [review, setTestSubtitle]);

  // Стрелки ← → листают вопросы
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'ArrowLeft') goTo(index - 1);
      if (e.key === 'ArrowRight') goTo(index + 1);
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [index, goTo]);

  const correctCount = useMemo(() => questions.filter((q) => q.status === 'correct').length, [questions]);

  if (loading) {
    return <div className="tq-page"><div className="tq-state">Проверяем ответы…</div></div>;
  }

  if (!review || !question) {
    return (
      <div className="tq-page">
        <div className="tq-state">
          {error || 'В этом тесте нет вопросов'}
          <button className="tq-btn tq-btn--ghost" type="button" onClick={() => navigate('/tests')}>
            К списку тестов
          </button>
        </div>
      </div>
    );
  }

  /* ---------- блок ответа по типу вопроса ---------- */

  const renderChoice = () => {
    const isMulti = question.type === 'multi_choice';
    const picked = Array.isArray(question.userAnswer) ? question.userAnswer : [];
    const correct = question.correctOptionIds ?? [];

    return (
      <ul className="tqr-options" aria-label="Варианты ответа">
        {question.options?.map((opt, i) => {
          const state = optionState(picked.includes(opt.id), correct.includes(opt.id), isMulti);
          const tag = optionTag(state, isMulti);
          return (
            <li key={opt.id} className={`tqr-option tqr-option--${state}`}>
              <span className="tq-option-letter">{LETTERS[i]}</span>
              <span className="tq-option-text">{opt.text}</span>
              {tag && <span className="tqr-tag">{tag}</span>}
              {state === 'right' || state === 'key' ? <Mark kind="ok" />
                : state === 'wrong' ? <Mark kind="bad" />
                : state === 'missed' ? <Mark kind="missed" />
                : <span className={`tq-option-mark ${isMulti ? 'tq-option-mark--check' : 'tq-option-mark--radio'}`} />}
            </li>
          );
        })}
      </ul>
    );
  };

  const renderOpen = () => {
    const user = typeof question.userAnswer === 'string' ? question.userAnswer.trim() : '';
    const accepted = question.acceptedAnswers ?? [];
    const isCorrect = question.status === 'correct';

    return (
      <div className="tqr-open">
        <p className="tq-open-label">Ваш ответ</p>
        <div className={`tqr-answer ${isCorrect ? 'tqr-answer--right' : 'tqr-answer--wrong'}${user ? '' : ' is-empty'}`}>
          <span className="tqr-answer-text">{user || 'Нет ответа'}</span>
          <span className="tqr-tag">{isCorrect ? 'Верно' : 'Неверно'}</span>
          <Mark kind={isCorrect ? 'ok' : 'bad'} />
        </div>

        {!isCorrect && accepted.length > 0 && (
          <>
            <p className="tq-open-label">Правильный ответ</p>
            <div className="tqr-answer tqr-answer--key">
              <span className="tqr-answer-text">{accepted[0]}</span>
              <span className="tqr-tag">Верный ответ</span>
              <Mark kind="ok" />
            </div>
            {accepted.length > 1 && (
              <p className="tqr-alt">
                Также принимается: {accepted.slice(1).map((a) => `«${a}»`).join(', ')}
              </p>
            )}
          </>
        )}
      </div>
    );
  };

  // Без ответа строки ответа на бэкенде нет, а значит нет и эталона
  const isSkipped = question.type === 'open_answer'
    ? !(typeof question.userAnswer === 'string' && question.userAnswer.trim())
    : !(Array.isArray(question.userAnswer) && question.userAnswer.length > 0);

  // Подсказка под вопросом
  let hint = '';
  if (question.type === 'open_answer') {
    hint = 'Введите одно слово или число';
  } else if (question.type === 'multi_choice') {
    const picked = Array.isArray(question.userAnswer) ? question.userAnswer : [];
    const correct = question.correctOptionIds ?? [];
    const right = picked.filter((id) => correct.includes(id)).length;
    const extra = picked.length - right;
    hint = `Верно выбрано ${right} из ${correct.length}` + (extra > 0 ? ` · ${extra} ${extraLabel(extra)}` : '');
  }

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
              <span className={`tq-chip tqr-chip-status tqr-chip-status--${question.status}`}>
                {STATUS_LABEL[question.status]}
              </span>
              <span className="tq-chip tq-chip--type">{TYPE_LABEL[question.type]}</span>
            </div>

            <div className="tq-progress" role="progressbar" aria-valuemin={0} aria-valuemax={total} aria-valuenow={index + 1}>
              <div className="tq-progress-fill" style={{ width: `${((index + 1) / total) * 100}%` }} />
            </div>

            <h3 className="tq-question-text">{question.text}</h3>
            {hint && <p className="tq-hint">{hint}</p>}

            {question.type === 'open_answer' ? renderOpen() : renderChoice()}

            {isSkipped && <p className="tqr-alt">Вы не ответили на этот вопрос.</p>}

            {question.explanation && (
              <div className="tqr-explain">
                <p className="tqr-explain-title">Пояснение</p>
                <p>{question.explanation}</p>
              </div>
            )}

            <div className="tq-footer">
              <button className="tq-btn tq-btn--ghost" type="button" disabled={index === 0} onClick={() => goTo(index - 1)}>
                ← Назад
              </button>
              <button className="tq-btn tq-btn--dark" type="button" disabled={index === total - 1} onClick={() => goTo(index + 1)}>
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
              {questions.map((q, i) => (
                <button
                  key={q.id}
                  type="button"
                  className={`tq-nav-cell ${i === index ? 'is-current' : `is-${q.status}`}`}
                  aria-label={`Вопрос ${i + 1}: ${STATUS_LABEL[q.status].replace(/^\S+\s/, '').toLowerCase()}`}
                  aria-current={i === index ? 'step' : undefined}
                  onClick={() => goTo(i)}
                >
                  {i + 1}
                </button>
              ))}
            </div>

            <ul className="tq-legend">
              <li><i className="tq-dot tq-dot--ok" />верно</li>
              <li><i className="tq-dot tq-dot--bad" />неверно</li>
              <li><i className="tq-dot tq-dot--partial" />частично</li>
              <li><i className="tq-dot tq-dot--current" />текущий</li>
            </ul>

            <div style={{ display: 'flex', alignItems: 'center', gap: 12, margin: '0 0 12px' }}>
              <span style={{ fontSize: 28, fontWeight: 700, lineHeight: 1 }}>
                {review.grade != null ? review.grade : '—'}
              </span>
              <span style={{ fontSize: 13, color: '#707071' }}>
                Оценка за попытку
                {review.scorePct != null
                  ? ` · ${Math.round(review.scorePct * (review.scorePct <= 1 ? 100 : 1))}% верных`
                  : ''}
              </span>
            </div>

            <p className="tq-counter">Верно: {correctCount} из {total}</p>

            <div className="tq-nav-actions">
              <button
                className="tq-btn tq-btn--ghost tq-btn--block"
                type="button"
                onClick={() => navigate('/results', { state: { attemptId } })}
              >
                К результатам
              </button>
              <button className="tq-btn tq-btn--dark tq-btn--block" type="button" onClick={() => navigate('/tests')}>
                Завершить разбор
              </button>
            </div>
          </div>
        </aside>
      </div>
    </div>
  );
};

export default TestReviewPage;
