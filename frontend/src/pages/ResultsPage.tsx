import { useEffect, useMemo, useState } from 'react';
import { useLocation, useNavigate, useOutletContext, useParams } from 'react-router-dom';
import {
  attemptTimeStore, attemptStatsStore, savedAttemptStore, TYPE_LABEL,
  type QuestionType, type ReviewData, type ReviewStatus,
} from '../api/tests';
import { useAttemptReview } from '../utils/useAttemptReview';
import './TestQuestionPage.css'; // общий каркас: вкладки, панели, кнопки, сетка номеров, легенда
import './TestReviewPage.css';   // цвета статусов «верно / неверно / частично»
import './ResultsPage.css';

/* ===================== ВСПОМОГАТЕЛЬНОЕ ===================== */

const STATUS_LABEL: Record<ReviewStatus, string> = {
  correct: 'Верно',
  wrong: 'Неверно',
  partial: 'Частично',
};

const PASS_GRADE = 3;   // оценка 3 и выше — тест пройден
const LOW_PERCENT = 60; // полоса темы краснеет ниже этого значения

const formatDuration = (totalSeconds: number): string => {
  const h = Math.floor(totalSeconds / 3600);
  const m = Math.floor((totalSeconds % 3600) / 60);
  const s = totalSeconds % 60;
  const pad = (n: number) => String(n).padStart(2, '0');
  return h > 0 ? `${h}:${pad(m)}:${pad(s)}` : `${pad(m)}:${pad(s)}`;
};

// scorePct на бэкенде бывает долей (0..1) или процентами — приводим к процентам, как в разборе
const toPercent = (scorePct: number | null, correct: number, total: number): number => {
  if (scorePct != null) return Math.round(scorePct * (scorePct <= 1 ? 100 : 1));
  return total > 0 ? Math.round((correct / total) * 100) : 0;
};

interface Group {
  key: string;
  label: string;
  percent: number;
}

/** Доля верных по группе считается так же, как итог: «частично» в верные не входит. */
const buildGroups = (review: ReviewData): { title: string; groups: Group[] } | null => {
  const make = (keyOf: (q: ReviewData['questions'][number]) => string, labelOf: (key: string) => string) => {
    const buckets = new Map<string, { total: number; correct: number }>();
    review.questions.forEach((q) => {
      const key = keyOf(q);
      const b = buckets.get(key) ?? { total: 0, correct: 0 };
      b.total += 1;
      if (q.status === 'correct') b.correct += 1;
      buckets.set(key, b);
    });
    return [...buckets.entries()].map(([key, b]) => ({
      key,
      label: labelOf(key),
      percent: Math.round((b.correct / b.total) * 100),
    }));
  };

  // Бэкенд тем у вопросов не отдаёт (в topic лежит название курса), поэтому
  // разбивка по темам появится сама, когда тем станет больше одной.
  const topics = new Set(review.questions.map((q) => q.topic).filter(Boolean));
  if (topics.size >= 2 && review.questions.every((q) => q.topic)) {
    return { title: 'Результаты по темам', groups: make((q) => q.topic as string, (k) => k) };
  }

  // Пока тем нет — показываем разбивку по типам вопросов (это реальные данные попытки)
  const byType = make((q) => q.type, (k) => TYPE_LABEL[k as QuestionType]);
  return byType.length >= 2 ? { title: 'Результаты по типам вопросов', groups: byType } : null;
};

/* ---------- скачивание результата (CSV, открывается в Excel) ---------- */

// Ячейки, начинающиеся с = + - @, Excel считает формулой; текст вопросов приходит от ML
const csvCell = (value: string | number): string => {
  const text = String(value);
  const safe = /^[=+\-@\t\r]/.test(text) ? `'${text}` : text;
  return `"${safe.replace(/"/g, '""')}"`;
};

const downloadCsv = (review: ReviewData, rows: (string | number)[][]) => {
  // BOM + «;» — чтобы Excel в русской локали открыл кодировку и столбцы правильно
  const csv = '\uFEFF' + rows.map((r) => r.map(csvCell).join(';')).join('\r\n');
  const url = URL.createObjectURL(new Blob([csv], { type: 'text/csv;charset=utf-8' }));
  const link = document.createElement('a');
  link.href = url;
  link.download = `Результат — ${review.title}`.replace(/[\\/:*?"<>|]+/g, ' ').trim() + '.csv';
  document.body.appendChild(link);
  link.click();
  link.remove();
  URL.revokeObjectURL(url);
};

/* ===================== КОЛЬЦО ===================== */

const RING_SIZE = 220;
const RING_STROKE = 26;
const RING_R = (RING_SIZE - RING_STROKE) / 2;
const RING_LEN = 2 * Math.PI * RING_R;

const Ring = ({ percent, correct, total }: { percent: number; correct: number; total: number }) => {
  // Сначала рисуем пустое кольцо, потом заполняем — так работает CSS-анимация
  const [shown, setShown] = useState(false);
  useEffect(() => {
    const id = requestAnimationFrame(() => setShown(true));
    return () => cancelAnimationFrame(id);
  }, []);

  const filled = Math.min(Math.max(percent, 0), 100) / 100;

  return (
    <div className="tqres-ring" role="img" aria-label={`Верно ${correct} из ${total}, ${percent}%`}>
      <svg viewBox={`0 0 ${RING_SIZE} ${RING_SIZE}`} aria-hidden="true">
        <circle className="tqres-ring-track" cx={RING_SIZE / 2} cy={RING_SIZE / 2} r={RING_R} strokeWidth={RING_STROKE} />
        <circle
          className="tqres-ring-fill"
          cx={RING_SIZE / 2}
          cy={RING_SIZE / 2}
          r={RING_R}
          strokeWidth={RING_STROKE}
          strokeDasharray={RING_LEN}
          strokeDashoffset={shown ? RING_LEN * (1 - filled) : RING_LEN}
        />
      </svg>
      <div className="tqres-ring-label" aria-hidden="true">
        <span className="tqres-ring-score">{correct} / {total}</span>
        <span className="tqres-ring-percent">{percent}%</span>
      </div>
    </div>
  );
};

/* ===================== СТРАНИЦА ===================== */

const ResultsPage = () => {
  const navigate = useNavigate();
  const location = useLocation();
  const { attemptId: paramId } = useParams<{ attemptId: string }>();

  // Основной адрес — /attempts/:attemptId/results; /results со state оставлен для старых переходов
  const stateId = (location.state as { attemptId?: string } | null)?.attemptId;
  const attemptId = paramId ?? stateId;

  const outlet = useOutletContext<{ setTestSubtitle?: (s: string) => void } | null>();
  const setTestSubtitle = outlet?.setTestSubtitle;

  useEffect(() => {
    if (!attemptId) navigate('/tests', { replace: true });
  }, [attemptId, navigate]);

  const { review, loading, error } = useAttemptReview(attemptId);

  // Как и разбор: запоминаем попытку и оценку, чтобы они сразу появились в списке «Мои тесты»
  useEffect(() => {
    if (!review) return;
    savedAttemptStore.save({
      testId: review.testId,
      attemptId: review.id,
      grade: review.grade,
      savedAt: Date.now(),
    });
    // Верные ответы нужны «готовности к сессии» на странице курсов
    attemptStatsStore.save(review.id, review.questions.filter((q) => q.status === 'correct').length);
  }, [review]);

  useEffect(() => {
    if (!review || !setTestSubtitle) return;
    setTestSubtitle(`Результаты теста · ${review.courseName || review.title}`);
    return () => setTestSubtitle('');
  }, [review, setTestSubtitle]);

  const questions = review?.questions;
  const stats = useMemo(() => {
    const list = questions ?? [];
    const count = (s: ReviewStatus) => list.filter((q) => q.status === s).length;
    return { total: list.length, correct: count('correct'), wrong: count('wrong'), partial: count('partial') };
  }, [questions]);

  const groups = useMemo(() => (review ? buildGroups(review) : null), [review]);

  /* ---------- состояния ---------- */

  if (!attemptId || loading) {
    return <div className="tq-page"><div className="tq-state">Проверяем ответы…</div></div>;
  }

  if (!review || stats.total === 0) {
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

  /* ---------- данные для отображения ---------- */

  const { total, correct, wrong, partial } = stats;
  const percent = toPercent(review.scorePct, correct, total);
  const grade = review.grade;
  const passed = grade != null ? grade >= PASS_GRADE : null;
  const spentSeconds = attemptTimeStore.get(review.id);

  const firstMistake = review.questions.findIndex((q) => q.status !== 'correct');
  const hasMistakes = firstMistake !== -1;

  const openReview = (questionIndex: number) =>
    navigate(`/attempts/${review.id}/review?q=${questionIndex + 1}`);

  const handleDownload = () => {
    downloadCsv(review, [
      ['Тест', review.title],
      ['Курс', review.courseName || '—'],
      ['Оценка', grade ?? '—'],
      ['Верно', `${correct} из ${total} (${percent}%)`],
      ['Неверно', wrong],
      ['Частично', partial],
      ...(spentSeconds != null ? [['Время', formatDuration(spentSeconds)]] : []),
      [],
      ['№', 'Вопрос', 'Результат'],
      ...review.questions.map((q, i) => [i + 1, q.text, STATUS_LABEL[q.status]]),
    ]);
  };

  return (
    <div className="tq-page">
      <div className="tq-grid">
        {/* ===== Результат ===== */}
        <section className="tq-section">
          <h2 className="tq-tab">Результат</h2>
          <div className="tq-panel tq-panel--question tqres-panel">
            <div className="tqres-summary">
              <Ring percent={percent} correct={correct} total={total} />

              <div className="tqres-facts">
                {(passed !== null || grade != null) && (
                  <div className="tqres-badges">
                    {passed !== null && (
                      <span className={`tqres-badge ${passed ? 'tqres-badge--ok' : 'tqres-badge--bad'}`}>
                        {passed ? 'Тест пройден' : 'Тест не пройден'}
                      </span>
                    )}
                    {grade != null && (
                      <span className="tqres-grade">
                        Оценка <strong>{grade}</strong>
                      </span>
                    )}
                  </div>
                )}

                <dl className="tqres-stats">
                  <div className="tqres-stat">
                    <dt><i className="tqres-dot tqres-dot--ok" />Верно</dt>
                    <dd>{correct}</dd>
                  </div>
                  <div className="tqres-stat">
                    <dt><i className="tqres-dot tqres-dot--bad" />Неверно</dt>
                    <dd>{wrong}</dd>
                  </div>
                  <div className="tqres-stat">
                    <dt><i className="tqres-dot tqres-dot--partial" />Частично</dt>
                    <dd>{partial}</dd>
                  </div>
                  {spentSeconds != null && (
                    <div className="tqres-stat">
                      <dt><i className="tqres-dot tqres-dot--time" />Время</dt>
                      <dd>{formatDuration(spentSeconds)}</dd>
                    </div>
                  )}
                </dl>
              </div>
            </div>

            {groups && (
              <section className="tqres-groups" aria-labelledby="tqres-groups-title">
                <h3 id="tqres-groups-title" className="tqres-groups-title">{groups.title}</h3>
                {groups.groups.map((g) => (
                  <div key={g.key} className="tqres-group">
                    <div className="tqres-group-head">
                      <span className="tqres-group-name">{g.label}</span>
                      <span className="tqres-group-value">{g.percent}%</span>
                    </div>
                    <div
                      className="tqres-bar"
                      role="progressbar"
                      aria-label={g.label}
                      aria-valuemin={0}
                      aria-valuemax={100}
                      aria-valuenow={g.percent}
                    >
                      <div
                        className={`tqres-bar-fill${g.percent < LOW_PERCENT ? ' is-low' : ''}`}
                        style={{ width: `${g.percent}%` }}
                      />
                    </div>
                  </div>
                ))}
              </section>
            )}

            <div className="tqres-actions">
              <button
                className="tq-btn tq-btn--dark"
                type="button"
                onClick={() => openReview(hasMistakes ? firstMistake : 0)}
              >
                {hasMistakes ? 'Разобрать ошибки' : 'Открыть разбор'}
              </button>
              <button
                className="tq-btn tq-btn--ghost"
                type="button"
                onClick={() => navigate(`/tests/${review.testId}/take`)}
              >
                Пройти заново
              </button>
            </div>
          </div>
        </section>

        {/* ===== Ответы ===== */}
        <aside className="tq-section">
          <h2 className="tq-tab">Ответы</h2>
          <div className="tq-panel tq-panel--nav">
            <div className="tq-nav-grid">
              {review.questions.map((q, i) => (
                <button
                  key={q.id}
                  type="button"
                  className={`tq-nav-cell tqres-cell is-${q.status}`}
                  aria-label={`Вопрос ${i + 1}: ${STATUS_LABEL[q.status].toLowerCase()}. Открыть разбор`}
                  onClick={() => openReview(i)}
                >
                  {i + 1}
                </button>
              ))}
            </div>

            <ul className="tq-legend">
              <li><i className="tq-dot tq-dot--ok" />верно</li>
              <li><i className="tq-dot tq-dot--bad" />неверно</li>
              <li><i className="tq-dot tq-dot--partial" />частично</li>
            </ul>

            <p className="tq-counter">Верно: {correct} из {total}</p>
            <p className="tqres-hint">Нажмите на номер вопроса, чтобы открыть разбор</p>

            <div className="tq-nav-actions">
              <button className="tq-btn tq-btn--ghost tq-btn--block" type="button" onClick={handleDownload}>
                Скачать результат
              </button>
              <button className="tq-btn tq-btn--dark tq-btn--block" type="button" onClick={() => navigate('/tests')}>
                К списку тестов
              </button>
            </div>
          </div>
        </aside>
      </div>
    </div>
  );
};

export default ResultsPage;
