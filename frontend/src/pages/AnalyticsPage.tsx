import { useEffect, useMemo, useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import './AnalyticsPage.css';
import { coursesApi, type CourseDto } from '../api/courses';
import { testsApi, type Difficulty, type TestListItem } from '../api/tests';
import apiClient from '../api/client';

/* ===================== КОНСТАНТЫ ===================== */

const PASS_THRESHOLD = 60;
const DAY_MS = 24 * 60 * 60 * 1000;
const BAR_SCALE = 1.4;
const SAVED_ATTEMPT_PREFIX = 'exam-assistant:saved-attempt:';
const COURSE_COLORS = ['#8F6DF2', '#7DDBA0', '#E66A6A', '#F1D95A', '#6FB3F2'];
const DEFAULT_AMOUNTS: AmountKind[] = ['min', 'medium', 'max'];

/* ===================== ФОРМАТ БЭКЕНДА ===================== */

type Numeric = number | string | null | undefined;

interface SummaryQuestionRaw {
  questionId?: string | null;
  text?: string | null;
  difficultyQuestion?: Numeric;
  isCorrect?: boolean | string | null;
  correct?: boolean | string | null;
  score?: Numeric;
}

interface SummaryAttemptRaw {
  attemptId?: string | null;
  score?: Numeric;
  questions?: SummaryQuestionRaw[] | null;
}

interface SummaryTestRaw {
  title?: string | null;
  percentOfCorrect?: Numeric;
  maxScoreTest?: Numeric;
  isPassed?: boolean | string | null;
  passed?: boolean | string | null;
  numberOfAttempts?: Numeric;
  avgPercentTest?: Numeric;
  bestPercentTest?: Numeric;
  percentPassedAttempts?: Numeric;
  dynamics?: Numeric;
  attempts?: SummaryAttemptRaw[] | null;
}

/* ===================== UI-ТИПЫ ===================== */

interface SummaryQuestion {
  id: string;
  text: string;
  difficulty: number;
  correct: boolean;
  score: number;
}

interface SummaryAttempt {
  id: string;
  score: number;
  questions: SummaryQuestion[];
}

interface SummaryTest {
  title: string;
  percent: number;
  maxScore: number;
  passed: boolean;
  attemptsCount: number;
  avgPercent: number;
  bestPercent: number;
  percentPassedAttempts: number;
  dynamics: number;
  attempts: SummaryAttempt[];
}

interface CourseEntry {
  summary: SummaryTest;
  meta?: TestListItem;
}

interface CourseGroup {
  key: string;
  title: string;
  entries: CourseEntry[];
  avg: number;
  testsCount: number;
  attemptsCount: number;
  completedCount: number;
  dynamics: number;
}

interface SavedAttemptLite {
  testId: string;
  savedAt: number;
}

interface WeekPoint {
  label: string;
  count: number;
}

interface WeakTopicRow {
  label: string;
  context: string;
  percent: number;
}

interface DetailTopicRow {
  label: string;
  percent: number;
  dynamics: number;
}

interface DetailData {
  avg: number;
  attemptsCount: number;
  questionsSolved: number;
  streak: number;
  recent: { score: number; title: string }[];
  topics: DetailTopicRow[];
  weak: DetailTopicRow[];
  weakestLabel: string;
}

type Period = '7d' | '30d' | 'semester' | 'all';
type AmountKind = 'min' | 'medium' | 'max';
type TypeFilter = 'all' | 'regular' | 'errors';

interface FilterState {
  period: Period;
  typeFilter: TypeFilter;
  amounts: AmountKind[];
  difficulties: Difficulty[];
  courseId: string;
}

/* ===================== НОРМАЛИЗАЦИЯ ===================== */

const isRecord = (value: unknown): value is Record<string, unknown> =>
  typeof value === 'object' && value !== null;

function toNumber(value: unknown, fallback = 0): number {
  if (value === null || value === undefined || value === '') return fallback;
  const parsed = typeof value === 'number' ? value : Number(value);
  return Number.isFinite(parsed) ? parsed : fallback;
}

function toBoolean(value: unknown): boolean | null {
  if (typeof value === 'boolean') return value;
  if (value === 'true') return true;
  if (value === 'false') return false;
  return null;
}

function firstBoolean(...values: unknown[]): boolean | null {
  for (const value of values) {
    const parsed = toBoolean(value);
    if (parsed !== null) return parsed;
  }
  return null;
}

function normalizeQuestion(raw: SummaryQuestionRaw): SummaryQuestion {
  const score = toNumber(raw.score);
  return {
    id: raw.questionId ?? '',
    text: raw.text ?? '',
    difficulty: toNumber(raw.difficultyQuestion),
    correct: firstBoolean(raw.isCorrect, raw.correct) ?? score > 0,
    score,
  };
}

function normalizeAttempt(raw: SummaryAttemptRaw): SummaryAttempt {
  return {
    id: raw.attemptId ?? '',
    score: toNumber(raw.score),
    questions: Array.isArray(raw.questions) ? raw.questions.map(normalizeQuestion) : [],
  };
}

function normalizeTest(raw: SummaryTestRaw): SummaryTest {
  const attempts = Array.isArray(raw.attempts) ? raw.attempts.map(normalizeAttempt) : [];
  const bestPercent = toNumber(raw.bestPercentTest);

  return {
    title: raw.title?.trim() || 'Без названия',
    percent: toNumber(raw.percentOfCorrect),
    maxScore: toNumber(raw.maxScoreTest),
    passed: firstBoolean(raw.isPassed, raw.passed) ?? bestPercent >= PASS_THRESHOLD,
    attemptsCount: toNumber(raw.numberOfAttempts, attempts.length),
    avgPercent: toNumber(raw.avgPercentTest),
    bestPercent,
    percentPassedAttempts: toNumber(raw.percentPassedAttempts),
    dynamics: toNumber(raw.dynamics),
    attempts,
  };
}

function normalizeSummary(data: unknown): SummaryTest[] {
  const list = Array.isArray(data)
    ? data
    : isRecord(data) && Array.isArray(data.summary)
      ? data.summary
      : [];

  return list
    .filter(isRecord)
    .map((item) => normalizeTest(item as unknown as SummaryTestRaw));
}

/* ===================== ВСПОМОГАТЕЛЬНОЕ ===================== */

const roundPercent = (value: number): number => {
  const safe = Number.isFinite(value) ? value : 0;
  return Math.round(safe * 10) / 10;
};

const clampPercent = (value: number): number => {
  if (!Number.isFinite(value)) return 0;
  return Math.max(0, Math.min(100, value));
};

const formatPercent = (value: number): string => {
  const rounded = roundPercent(value);
  return `${Number.isInteger(rounded) ? rounded : rounded.toFixed(1)}%`;
};

const formatDynamics = (value: number): string => {
  const rounded = roundPercent(value);
  if (rounded === 0) return '0%';
  return `${rounded > 0 ? '▲' : '▼'} ${formatPercent(Math.abs(rounded))}`;
};

const dynamicsTone = (value: number): 'up' | 'down' | 'flat' => {
  const rounded = roundPercent(value);
  if (rounded > 0) return 'up';
  if (rounded < 0) return 'down';
  return 'flat';
};

const average = (values: number[]): number => {
  if (values.length === 0) return 0;
  return values.reduce((sum, value) => sum + value, 0) / values.length;
};

const normalizeKey = (value: string): string =>
  value.trim().toLowerCase().replace(/ё/g, 'е').replace(/\s+/g, ' ');

const shorten = (value: string, maxLength: number): string => {
  const clean = value.trim();
  if (clean.length <= maxLength) return clean;
  return `${clean.slice(0, maxLength - 1).trimEnd()}…`;
};

const pluralTests = (count: number): string => {
  const abs = Math.abs(count);
  const lastTwo = abs % 100;
  const last = abs % 10;
  if (last === 1 && lastTwo !== 11) return 'тест';
  if (last >= 2 && last <= 4 && (lastTwo < 12 || lastTwo > 14)) return 'теста';
  return 'тестов';
};

const createDefaultFilters = (): FilterState => ({
  period: 'semester',
  typeFilter: 'all',
  amounts: [...DEFAULT_AMOUNTS],
  difficulties: [],
  courseId: 'all',
});

/* ===================== ДАТЫ И АКТИВНОСТЬ ===================== */

const pad2 = (value: number): string => String(value).padStart(2, '0');

const dayKey = (date: Date): string =>
  `${date.getFullYear()}-${pad2(date.getMonth() + 1)}-${pad2(date.getDate())}`;

const parseDayKey = (key: string): Date => {
  const [year, month, day] = key.split('-').map(Number);
  return new Date(year, month - 1, day);
};

const startOfWeek = (date: Date): Date => {
  const result = new Date(date.getFullYear(), date.getMonth(), date.getDate());
  const offset = (result.getDay() + 6) % 7;
  result.setDate(result.getDate() - offset);
  return result;
};

const computeStreak = (attempts: SavedAttemptLite[]): number => {
  if (attempts.length === 0) return 0;

  const days = new Set<string>();
  for (const attempt of attempts) {
    const date = new Date(attempt.savedAt);
    if (Number.isNaN(date.getTime())) continue;
    days.add(dayKey(date));
  }
  if (days.size === 0) return 0;

  const sorted = [...days].sort();
  const cursor = parseDayKey(sorted[sorted.length - 1]);
  let streak = 0;

  while (days.has(dayKey(cursor))) {
    streak += 1;
    cursor.setDate(cursor.getDate() - 1);
  }

  return streak;
};

function readSavedAttempts(): SavedAttemptLite[] {
  const result: SavedAttemptLite[] = [];
  try {
    for (let index = 0; index < localStorage.length; index += 1) {
      const key = localStorage.key(index);
      if (!key || !key.startsWith(SAVED_ATTEMPT_PREFIX)) continue;

      const raw = localStorage.getItem(key);
      if (!raw) continue;

      const parsed: unknown = JSON.parse(raw);
      if (!isRecord(parsed)) continue;

      const savedAt = toNumber(parsed.savedAt);
      if (savedAt <= 0) continue;

      const testId =
        typeof parsed.testId === 'string' && parsed.testId
          ? parsed.testId
          : key.slice(SAVED_ATTEMPT_PREFIX.length);

      result.push({ testId, savedAt });
    }
  } catch {
    /* localStorage может быть недоступен — тогда активность пустая */
  }
  return result;
}

/* ===================== ГРУППЫ И ФИЛЬТРЫ ===================== */

const entryAverage = (entry: CourseEntry): number => {
  if (entry.summary.attempts.length > 0) {
    return average(entry.summary.attempts.map((attempt) => clampPercent(attempt.score)));
  }
  return clampPercent(entry.summary.bestPercent);
};

function buildCourseGroup(key: string, title: string, entries: CourseEntry[]): CourseGroup {
  const attemptsCount = entries.reduce(
    (sum, entry) =>
      sum + (entry.summary.attemptsCount > 0 ? entry.summary.attemptsCount : entry.summary.attempts.length),
    0,
  );

  return {
    key,
    title,
    entries,
    avg: average(entries.map(entryAverage)),
    testsCount: entries.length,
    attemptsCount,
    completedCount: entries.filter(
      (entry) => entry.summary.attempts.length > 0 || entry.summary.attemptsCount > 0,
    ).length,
    dynamics: average(entries.map((entry) => entry.summary.dynamics)),
  };
}

const amountBucket = (count: number | null | undefined): AmountKind | null => {
  if (count === null || count === undefined) return null;
  if (count <= 5) return 'min';
  if (count <= 10) return 'medium';
  return 'max';
};

function passesEntryFilters(
  entry: CourseEntry,
  amounts: AmountKind[],
  difficulties: Difficulty[],
): boolean {
  const meta = entry.meta;
  const amountsActive = amounts.length > 0 && amounts.length < DEFAULT_AMOUNTS.length;

  if (amountsActive) {
    const bucket = amountBucket(meta?.questionCount);
    if (!bucket || !amounts.includes(bucket)) return false;
  }

  if (difficulties.length > 0) {
    if (!meta?.difficulty || !difficulties.includes(meta.difficulty)) return false;
  }

  return true;
}

/* ===================== ПОДПИСИ ФИЛЬТРОВ ===================== */

const PERIOD_OPTIONS: { value: Period; label: string }[] = [
  { value: '7d', label: '7 дней' },
  { value: '30d', label: '30 дней' },
  { value: 'semester', label: 'Семестр' },
  { value: 'all', label: 'Всё время' },
];

const PERIOD_LABELS: Record<Period, string> = {
  '7d': '7 дней',
  '30d': '30 дней',
  semester: 'Семестр',
  all: 'Всё время',
};

const PERIOD_DAYS: Record<Period, number | null> = {
  '7d': 7,
  '30d': 30,
  semester: 56,
  all: null,
};

const AMOUNT_OPTIONS: { value: AmountKind; label: string }[] = [
  { value: 'min', label: 'Минимум' },
  { value: 'medium', label: 'Среднее' },
  { value: 'max', label: 'Максимум' },
];

const DIFFICULTY_OPTIONS: { value: Difficulty; label: string }[] = [
  { value: 'easy', label: 'Легкая' },
  { value: 'medium', label: 'Средняя' },
  { value: 'hard', label: 'Сложная' },
];

const DIFFICULTY_LABELS: Record<Difficulty, string> = {
  easy: 'Легкая',
  medium: 'Средняя',
  hard: 'Сложная',
};

const TYPE_OPTIONS: { value: TypeFilter; label: string }[] = [
  { value: 'all', label: 'Все' },
  { value: 'regular', label: 'Обычные' },
  { value: 'errors', label: 'По ошибкам' },
];

const TYPE_LABELS: Record<TypeFilter, string> = {
  all: 'Все',
  regular: 'Обычные',
  errors: 'По ошибкам',
};

const difficultyFilterLabel = (values: Difficulty[]): string => {
  if (values.length === 0) return 'Любая';
  if (values.length === 1) return DIFFICULTY_LABELS[values[0]];
  return `Выбрано ${values.length}`;
};

/* ===================== МЕЛКИЕ КОМПОНЕНТЫ ===================== */

const MetricCard = ({ label, value }: { label: string; value: string }) => (
  <div className="analytics-metric-card">
    <span className="analytics-metric-label">{label}</span>
    <span className="analytics-metric-value">{value}</span>
  </div>
);

const Donut = ({ percent }: { percent: number }) => {
  const value = clampPercent(percent);
  return (
    <div
      className="analytics-donut"
      style={{ background: `conic-gradient(#8F6DF2 0 ${value}%, #E4D9FF ${value}% 100%)` }}
    >
      <div className="analytics-donut-inner">
        <span className="analytics-donut-value">{formatPercent(value)}</span>
      </div>
    </div>
  );
};

const DetailChart = ({ points }: { points: { score: number; title: string }[] }) => (
  <div className="analytics-detail-chart-wrap">
    <div className="analytics-detail-chart">
      <div className="analytics-pass-line">
        <span>проходной 60%</span>
      </div>
      {points.map((point, index) => (
        <div className="analytics-detail-slot" key={`${point.title}-${index}`}>
          <span className="analytics-detail-value">{formatPercent(point.score)}</span>
          <div
            className={`analytics-detail-bar${index === points.length - 1 ? ' is-latest' : ''}`}
            style={{ height: `${Math.max(0, clampPercent(point.score)) * BAR_SCALE}px` }}
            title={`${point.title}: ${formatPercent(point.score)}`}
          />
        </div>
      ))}
    </div>
    <div className="analytics-detail-labels">
      {points.map((point, index) => (
        <span key={`${point.title}-label-${index}`}>Т{index + 1}</span>
      ))}
    </div>
  </div>
);

/* ===================== СТРАНИЦА ===================== */

const AnalyticsPage = () => {
  const navigate = useNavigate();
  const filterRef = useRef<HTMLDivElement | null>(null);

  const [courses, setCourses] = useState<CourseDto[]>([]);
  const [testItems, setTestItems] = useState<TestListItem[]>([]);
  const [summary, setSummary] = useState<SummaryTest[]>([]);
  const [isLoading, setIsLoading] = useState(true);
  const [error, setError] = useState('');
  const [savedAttempts] = useState<SavedAttemptLite[]>(() => readSavedAttempts());

  const [filters, setFilters] = useState<FilterState>(createDefaultFilters);
  const [draft, setDraft] = useState<FilterState>(createDefaultFilters);
  const [popoverOpen, setPopoverOpen] = useState(false);

  useEffect(() => {
    let cancelled = false;

    const load = async () => {
      setIsLoading(true);
      setError('');

      let courseItems: CourseDto[] = [];
      try {
        const page = await coursesApi.getAll({ size: 100 });
        courseItems = Array.isArray(page?.content) ? page.content : [];
      } catch {
        courseItems = [];
      }

      try {
        const [items, summaryData] = await Promise.all([
          testsApi
            .listAll(courseItems.map((course) => ({ id: course.courseId, title: course.title })))
            .catch(() => [] as TestListItem[]),
          apiClient.get<unknown>('/summary').then((response) => response.data),
        ]);

        if (cancelled) return;
        setCourses(courseItems);
        setTestItems(items);
        setSummary(normalizeSummary(summaryData));
      } catch {
        if (!cancelled) {
          setError('Не удалось загрузить статистику. Попробуйте обновить страницу.');
        }
      } finally {
        if (!cancelled) setIsLoading(false);
      }
    };

    void load();
    return () => {
      cancelled = true;
    };
  }, []);

  useEffect(() => {
    if (!popoverOpen) return;

    const handlePointerDown = (event: MouseEvent) => {
      const target = event.target;
      if (filterRef.current && target instanceof Node && !filterRef.current.contains(target)) {
        setPopoverOpen(false);
      }
    };
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') setPopoverOpen(false);
    };

    document.addEventListener('mousedown', handlePointerDown);
    document.addEventListener('keydown', handleKeyDown);
    return () => {
      document.removeEventListener('mousedown', handlePointerDown);
      document.removeEventListener('keydown', handleKeyDown);
    };
  }, [popoverOpen]);

  const courseById = useMemo(
    () => new Map(courses.map((course) => [course.courseId, course])),
    [courses],
  );

  const metaByTitle = useMemo(() => {
    const map = new Map<string, TestListItem>();
    for (const item of testItems) {
      const key = normalizeKey(item.title);
      if (key && !map.has(key)) map.set(key, item);
    }
    return map;
  }, [testItems]);

  const allGroups = useMemo(() => {
    const grouped = new Map<string, { title: string; entries: CourseEntry[] }>();

    for (const test of summary) {
      const meta = metaByTitle.get(normalizeKey(test.title));
      let courseTitle = 'Другие тесты';

      if (meta) {
        const byId = meta.courseId ? courseById.get(meta.courseId) : undefined;
        const resolved = (meta.courseName || byId?.title || '').trim();
        if (resolved) courseTitle = resolved;
      }

      const key = normalizeKey(courseTitle) || 'other';
      const bucket = grouped.get(key) ?? { title: courseTitle, entries: [] };
      bucket.entries.push({ summary: test, meta });
      grouped.set(key, bucket);
    }

    return [...grouped.entries()]
      .map(([key, bucket]) => buildCourseGroup(key, bucket.title, bucket.entries))
      .sort((a, b) => b.avg - a.avg);
  }, [summary, metaByTitle, courseById]);

  const groups = useMemo(() => {
    if (
      (filters.amounts.length === 0 || filters.amounts.length === DEFAULT_AMOUNTS.length) &&
      filters.difficulties.length === 0
    ) {
      return allGroups;
    }

    return allGroups
      .map((group) => {
        const entries = group.entries.filter((entry) =>
          passesEntryFilters(entry, filters.amounts, filters.difficulties),
        );
        return entries.length > 0 ? buildCourseGroup(group.key, group.title, entries) : null;
      })
      .filter((group): group is CourseGroup => group !== null)
      .sort((a, b) => b.avg - a.avg);
  }, [allGroups, filters.amounts, filters.difficulties]);

  const selectedBase = filters.courseId === 'all'
    ? null
    : allGroups.find((group) => group.key === filters.courseId) ?? null;
  const selectedGroup = filters.courseId === 'all'
    ? null
    : groups.find((group) => group.key === filters.courseId) ?? null;
  const isCourseView = selectedBase !== null;

  const periodStarts = useMemo(() => {
    const days = PERIOD_DAYS[filters.period];
    if (days === null) return savedAttempts;
    const cutoff = Date.now() - days * DAY_MS;
    return savedAttempts.filter((attempt) => attempt.savedAt >= cutoff);
  }, [savedAttempts, filters.period]);

  const globalStreak = useMemo(() => computeStreak(periodStarts), [periodStarts]);

  const weeks = useMemo<WeekPoint[]>(() => {
    const current = startOfWeek(new Date());
    const points: WeekPoint[] = [];

    for (let index = 0; index < 8; index += 1) {
      const start = new Date(current);
      start.setDate(start.getDate() - (7 - index) * 7);
      const end = new Date(start);
      end.setDate(end.getDate() + 7);

      const count = periodStarts.filter(
        (attempt) => attempt.savedAt >= start.getTime() && attempt.savedAt < end.getTime(),
      ).length;

      points.push({ label: `Н${index + 1}`, count });
    }

    return points;
  }, [periodStarts]);

  const weekCounts = weeks.map((week) => week.count);
  const peakWeekCount = Math.max(0, ...weekCounts);
  const peakScale = Math.max(1, peakWeekCount);
  const currentWeekCount = weeks[weeks.length - 1]?.count ?? 0;

  const overallAverage = useMemo(
    () => average(groups.flatMap((group) => group.entries.map(entryAverage))),
    [groups],
  );

  const completedTests = useMemo(
    () => groups.reduce((sum, group) => sum + group.completedCount, 0),
    [groups],
  );

  const courseColors = useMemo(
    () => new Map(allGroups.map((group, index) => [group.key, COURSE_COLORS[index % COURSE_COLORS.length]])),
    [allGroups],
  );

  const weakTopics = useMemo<WeakTopicRow[]>(() => {
    const accumulator = new Map<
      string,
      { label: string; context: string; total: number; incorrect: number }
    >();

    for (const group of groups) {
      for (const entry of group.entries) {
        for (const attempt of entry.summary.attempts) {
          for (const question of attempt.questions) {
            const key = normalizeKey(question.text);
            if (!key) continue;

            const item = accumulator.get(key) ?? {
              label: shorten(question.text, 34),
              context: group.title,
              total: 0,
              incorrect: 0,
            };
            item.total += 1;
            item.incorrect += question.correct ? 0 : 1;
            accumulator.set(key, item);
          }
        }
      }
    }

    const fromQuestions = [...accumulator.values()]
      .filter((item) => item.total > 0)
      .map((item) => ({
        label: item.label,
        context: item.context,
        percent: clampPercent((item.incorrect * 100) / item.total),
      }))
      .sort((a, b) => b.percent - a.percent)
      .slice(0, 3);

    if (fromQuestions.length > 0) return fromQuestions;

    return groups
      .flatMap((group) =>
        group.entries.map((entry) => ({
          label: shorten(entry.summary.title, 34),
          context: group.title,
          percent: clampPercent(100 - entryAverage(entry)),
        })),
      )
      .sort((a, b) => b.percent - a.percent)
      .slice(0, 3);
  }, [groups]);

  const detail = useMemo<DetailData | null>(() => {
    if (!selectedGroup) return null;

    const allAttempts = selectedGroup.entries.flatMap((entry) =>
      entry.summary.attempts.map((attempt) => ({
        score: clampPercent(attempt.score),
        title: entry.summary.title,
      })),
    );
    const recent = allAttempts.slice(0, 8).reverse();

    const questionsSolved = selectedGroup.entries.reduce(
      (total, entry) =>
        total +
        entry.summary.attempts.reduce((sum, attempt) => sum + attempt.questions.length, 0),
      0,
    );

    const topicAccumulator = new Map<
      string,
      { label: string; total: number; correct: number; dynamicsSum: number; dynamicsCount: number }
    >();

    for (const entry of selectedGroup.entries) {
      for (const attempt of entry.summary.attempts) {
        for (const question of attempt.questions) {
          const key = normalizeKey(question.text);
          if (!key) continue;

          const item = topicAccumulator.get(key) ?? {
            label: shorten(question.text, 30),
            total: 0,
            correct: 0,
            dynamicsSum: 0,
            dynamicsCount: 0,
          };
          item.total += 1;
          item.correct += question.correct ? 1 : 0;
          item.dynamicsSum += entry.summary.dynamics;
          item.dynamicsCount += 1;
          topicAccumulator.set(key, item);
        }
      }
    }

    const topics: DetailTopicRow[] = [...topicAccumulator.values()]
      .map((item) => ({
        label: item.label,
        percent: clampPercent((item.correct * 100) / item.total),
        dynamics: item.dynamicsCount > 0 ? item.dynamicsSum / item.dynamicsCount : 0,
      }))
      .sort((a, b) => b.percent - a.percent)
      .slice(0, 5);

    const fallback: DetailTopicRow[] = selectedGroup.entries
      .map((entry) => ({
        label: shorten(entry.summary.title, 30),
        percent: entryAverage(entry),
        dynamics: entry.summary.dynamics,
      }))
      .sort((a, b) => b.percent - a.percent)
      .slice(0, 5);

    const topicRows = topics.length > 0 ? topics : fallback;
    const weak = [...topicRows].sort((a, b) => a.percent - b.percent).slice(0, 2);

    let streak = globalStreak;
    const testIds = new Set<string>();
    for (const entry of selectedGroup.entries) {
      if (entry.meta?.id) testIds.add(entry.meta.id);
    }
    if (testIds.size > 0) {
      streak = computeStreak(periodStarts.filter((attempt) => testIds.has(attempt.testId)));
    }

    return {
      avg: selectedGroup.avg,
      attemptsCount: selectedGroup.attemptsCount,
      questionsSolved,
      streak,
      recent,
      topics: topicRows,
      weak,
      weakestLabel: weak[0]?.label ?? selectedGroup.title,
    };
  }, [selectedGroup, periodStarts, globalStreak]);

  const bestCourses = groups.slice(0, 2);
  const attentionCourses = [...groups].reverse().slice(0, 2);
  const periodLabel = PERIOD_LABELS[filters.period];
  const courseTitleLabel = selectedBase?.title ?? 'Все курсы';

  const openPopover = () => {
    setDraft({
      ...filters,
      amounts: [...filters.amounts],
      difficulties: [...filters.difficulties],
    });
    setPopoverOpen(true);
  };

  const applyDraft = () => {
    const amounts = draft.amounts.length === 0 ? [...DEFAULT_AMOUNTS] : [...draft.amounts];
    const next: FilterState = {
      ...draft,
      amounts,
      difficulties: [...draft.difficulties],
    };
    setFilters(next);
    setDraft(next);
    setPopoverOpen(false);
  };

  const resetAll = () => {
    const next = createDefaultFilters();
    setFilters(next);
    setDraft(next);
    setPopoverOpen(false);
  };

  const toggleAmount = (value: AmountKind) => {
    setDraft((current) => ({
      ...current,
      amounts: current.amounts.includes(value)
        ? current.amounts.filter((item) => item !== value)
        : [...current.amounts, value],
    }));
  };

  const toggleDifficulty = (value: Difficulty) => {
    setDraft((current) => ({
      ...current,
      difficulties: current.difficulties.includes(value)
        ? current.difficulties.filter((item) => item !== value)
        : [...current.difficulties, value],
    }));
  };

  const openCourse = (key: string) => {
    setFilters((current) => ({ ...current, courseId: key }));
    setPopoverOpen(false);
  };

  const selectCourse = (key: string) => {
    setDraft((current) => ({ ...current, courseId: key }));
    setFilters((current) => ({ ...current, courseId: key }));
  };

  const showAllCourses = () => {
    setFilters((current) => ({ ...current, courseId: 'all' }));
  };

  const recommendation = detail
    ? detail.avg >= 80
      ? `Отличный результат! Закрепите «${detail.weakestLabel}», чтобы удерживать средний балл.`
      : `Повторите «${detail.weakestLabel}» и пройдите тест по ошибкам: +${Math.max(
          1,
          Math.round(80 - detail.avg),
        )}% к среднему баллу.`
    : 'Пройдите тест, чтобы получить персональные рекомендации.';

  return (
    <div className="analytics-page">
      <div className="analytics-filters-wrap" ref={filterRef}>
        <div className="analytics-filters" role="group" aria-label="Фильтры прогресса">
          <button
            type="button"
            className="analytics-filter-btn"
            onClick={openPopover}
            aria-expanded={popoverOpen}
            aria-haspopup="dialog"
          >
            <span className="analytics-filter-text">Курс: {courseTitleLabel}</span>
            <span className="analytics-caret">▾</span>
          </button>
          <button
            type="button"
            className="analytics-filter-btn"
            onClick={openPopover}
            aria-expanded={popoverOpen}
            aria-haspopup="dialog"
          >
            <span className="analytics-filter-text">Период: {periodLabel}</span>
            <span className="analytics-caret">▾</span>
          </button>
          <button
            type="button"
            className="analytics-filter-btn"
            onClick={openPopover}
            aria-expanded={popoverOpen}
            aria-haspopup="dialog"
          >
            <span className="analytics-filter-text">Типы: {TYPE_LABELS[filters.typeFilter]}</span>
            <span className="analytics-caret">▾</span>
          </button>
          <button
            type="button"
            className="analytics-filter-btn"
            onClick={openPopover}
            aria-expanded={popoverOpen}
            aria-haspopup="dialog"
          >
            <span className="analytics-filter-text">
              Сложность: {difficultyFilterLabel(filters.difficulties)}
            </span>
            <span className="analytics-caret">▾</span>
          </button>
          <button type="button" className="analytics-reset" onClick={resetAll}>
            Сбросить
          </button>
        </div>

        {popoverOpen && (
          <div className="analytics-popover" role="dialog" aria-label="Фильтры прогресса">
            <div className="analytics-popover-section">
              <h3>Курс</h3>
              <div className="analytics-radio-list" role="radiogroup" aria-label="Курс">
                <button
                  type="button"
                  role="radio"
                  aria-checked={draft.courseId === 'all'}
                  className={`analytics-radio${draft.courseId === 'all' ? ' is-active' : ''}`}
                  onClick={() => selectCourse('all')}
                >
                  <span className="analytics-radio-dot" />
                  <span>Все курсы</span>
                </button>
                {allGroups.map((group) => (
                  <button
                    key={group.key}
                    type="button"
                    role="radio"
                    aria-checked={draft.courseId === group.key}
                    className={`analytics-radio${draft.courseId === group.key ? ' is-active' : ''}`}
                    onClick={() => selectCourse(group.key)}
                  >
                    <span className="analytics-radio-dot" />
                    <span>{group.title}</span>
                  </button>
                ))}
              </div>
            </div>

            <div className="analytics-popover-section">
              <h3>Период</h3>
              <div className="analytics-chips">
                {PERIOD_OPTIONS.map((option) => (
                  <button
                    key={option.value}
                    type="button"
                    className={`analytics-chip${draft.period === option.value ? ' is-active' : ''}`}
                    onClick={() => setDraft((current) => ({ ...current, period: option.value }))}
                    aria-pressed={draft.period === option.value}
                  >
                    {option.label}
                  </button>
                ))}
              </div>
            </div>

            <div className="analytics-popover-section">
              <h3>Количество вопросов</h3>
              <div className="analytics-chips">
                {AMOUNT_OPTIONS.map((option) => (
                  <button
                    key={option.value}
                    type="button"
                    className={`analytics-chip${
                      draft.amounts.includes(option.value) ? ' is-active' : ''
                    }`}
                    onClick={() => toggleAmount(option.value)}
                    aria-pressed={draft.amounts.includes(option.value)}
                  >
                    {option.label}
                  </button>
                ))}
              </div>
            </div>

            <div className="analytics-popover-section">
              <h3>Сложность теста</h3>
              <div className="analytics-chips">
                {DIFFICULTY_OPTIONS.map((option) => (
                  <button
                    key={option.value}
                    type="button"
                    className={`analytics-chip${
                      draft.difficulties.includes(option.value) ? ' is-active' : ''
                    }`}
                    onClick={() => toggleDifficulty(option.value)}
                    aria-pressed={draft.difficulties.includes(option.value)}
                  >
                    {option.label}
                  </button>
                ))}
              </div>
            </div>

            <div className="analytics-popover-section">
              <h3>Типы</h3>
              <div className="analytics-chips">
                {TYPE_OPTIONS.map((option) => (
                  <button
                    key={option.value}
                    type="button"
                    className={`analytics-chip${
                      draft.typeFilter === option.value ? ' is-active' : ''
                    }`}
                    onClick={() => setDraft((current) => ({ ...current, typeFilter: option.value }))}
                    aria-pressed={draft.typeFilter === option.value}
                  >
                    {option.label}
                  </button>
                ))}
              </div>
              <p className="analytics-popover-hint">
                Тип влияет на подпись фильтра, статистика подбирается по всем доступным тестам.
              </p>
            </div>

            <div className="analytics-popover-actions">
              <button
                type="button"
                className="analytics-button analytics-button--ghost"
                onClick={() => setDraft(createDefaultFilters())}
              >
                Сбросить
              </button>
              <button
                type="button"
                className="analytics-button analytics-button--black"
                onClick={applyDraft}
              >
                Применить
              </button>
            </div>
          </div>
        )}
      </div>

      {isLoading ? (
        <div className="analytics-state">Загрузка статистики…</div>
      ) : error ? (
        <div className="analytics-state">{error}</div>
      ) : allGroups.length === 0 ? (
        <div className="analytics-state">
          Пока нет данных. Пройдите первый тест, чтобы увидеть прогресс.
        </div>
      ) : (
        <div className="analytics-layout">
          <section className="analytics-column analytics-column--main">
            <div className="analytics-column-head">
              {isCourseView ? 'Прогресс по курсу' : 'Общий прогресс'}
            </div>
            <div className="analytics-panel">
              <div className="analytics-metrics">
                <MetricCard
                  label={isCourseView ? 'Пройдено тестов' : 'Курсов в работе'}
                  value={isCourseView ? String(detail?.attemptsCount ?? 0) : String(groups.length)}
                />
                <MetricCard
                  label="Средний балл"
                  value={formatPercent(isCourseView ? detail?.avg ?? 0 : overallAverage)}
                />
                <MetricCard
                  label={isCourseView ? 'Вопросов решено' : 'Тестов пройдено'}
                  value={String(isCourseView ? detail?.questionsSolved ?? 0 : completedTests)}
                />
                <MetricCard
                  label="Серия дней"
                  value={String(isCourseView ? detail?.streak ?? 0 : globalStreak)}
                />
              </div>

              {isCourseView ? (
                detail ? (
                  <>
                    <div className="analytics-chart-block">
                      <h2 className="analytics-block-title">Результаты последних тестов</h2>
                      {detail.recent.length > 0 ? (
                        <DetailChart points={detail.recent} />
                      ) : (
                        <p className="analytics-empty-text">Пока нет завершённых попыток по курсу.</p>
                      )}
                    </div>

                    <div className="analytics-topics">
                      <h2 className="analytics-block-title">Результаты по темам</h2>
                      {detail.topics.length > 0 ? (
                        <div className="analytics-topic-list">
                          {detail.topics.map((topic, index) => (
                            <div className="analytics-topic-row" key={`${topic.label}-${index}`}>
                              <span className="analytics-topic-name" title={topic.label}>
                                {topic.label}
                              </span>
                              <span
                                className={`analytics-topic-dynamics is-${dynamicsTone(topic.dynamics)}`}
                              >
                                {formatDynamics(topic.dynamics)}
                              </span>
                              <span className="analytics-topic-track" aria-hidden="true">
                                <span
                                  className={`analytics-topic-fill${
                                    topic.percent < PASS_THRESHOLD ? ' is-low' : ''
                                  }`}
                                  style={{ width: `${clampPercent(topic.percent)}%` }}
                                />
                              </span>
                              <span className="analytics-topic-percent">
                                {formatPercent(topic.percent)}
                              </span>
                            </div>
                          ))}
                        </div>
                      ) : (
                        <p className="analytics-empty-text">Для этого курса пока нет вопросов.</p>
                      )}
                    </div>

                    <button
                      type="button"
                      className="analytics-button analytics-button--black analytics-button--wide"
                      onClick={() => navigate('/tests')}
                    >
                      Тест по слабым темам
                    </button>
                  </>
                ) : (
                  <p className="analytics-empty-text">По выбранным фильтрам нет тестов этого курса.</p>
                )
              ) : (
                <>
                  <h2 className="analytics-block-title">Прогресс по курсам</h2>
                  {groups.length > 0 ? (
                    <div className="analytics-course-list">
                      {groups.map((group) => {
                        const color = courseColors.get(group.key) ?? COURSE_COLORS[0];
                        const score = clampPercent(group.avg);
                        return (
                          <button
                            key={group.key}
                            type="button"
                            className="analytics-course-row"
                            onClick={() => openCourse(group.key)}
                          >
                            <span className="analytics-course-dot" style={{ background: color }} />
                            <span className="analytics-course-info">
                              <span className="analytics-course-name" title={group.title}>
                                {group.title}
                              </span>
                              <span
                                className={`analytics-course-meta is-${dynamicsTone(group.dynamics)}`}
                              >
                                {group.testsCount} {pluralTests(group.testsCount)} ·{' '}
                                {formatDynamics(group.dynamics)}
                              </span>
                            </span>
                            <span className="analytics-course-track" aria-hidden="true">
                              <span
                                className={`analytics-course-fill${score < PASS_THRESHOLD ? ' is-low' : ''}`}
                                style={{ width: `${score}%` }}
                              />
                            </span>
                            <span className="analytics-course-percent">{formatPercent(score)}</span>
                            <span className="analytics-course-chevron" aria-hidden="true">
                              ›
                            </span>
                          </button>
                        );
                      })}
                    </div>
                  ) : (
                    <p className="analytics-empty-text">По выбранным фильтрам нет тестов.</p>
                  )}

                  <div className="analytics-activity-block">
                    <div className="analytics-block-head">
                      <h2 className="analytics-block-title">Активность по неделям</h2>
                      <span className="analytics-block-note">
                        {currentWeekCount} {pluralTests(currentWeekCount)} за неделю
                      </span>
                    </div>

                    <div className="analytics-activity-chart">
                      {weeks.map((week) => {
                        const height =
                          week.count === 0
                            ? 0
                            : Math.max(8, Math.round((week.count / peakScale) * 128));
                        const isPeak = peakWeekCount > 0 && week.count === peakWeekCount;
                        return (
                          <div className="analytics-activity-slot" key={week.label}>
                            <div
                              className={`analytics-activity-bar${isPeak ? ' is-peak' : ''}`}
                              style={{ height: `${height}px` }}
                              title={`${week.label}: ${week.count} ${pluralTests(week.count)}`}
                              aria-label={`${week.label}: ${week.count} ${pluralTests(week.count)}`}
                            />
                            <span className="analytics-sr-only">
                              {week.label}: {week.count}
                            </span>
                          </div>
                        );
                      })}
                    </div>
                    <div className="analytics-activity-labels" aria-hidden="true">
                      {weeks.map((week) => (
                        <span key={week.label}>{week.label}</span>
                      ))}
                    </div>
                  </div>
                </>
              )}
            </div>
          </section>

          <aside className="analytics-column analytics-column--side">
            <div className="analytics-column-head">
              {isCourseView ? 'Рекомендации' : 'Сводка'}
            </div>
            <div className="analytics-panel analytics-panel--side">
              <div className="analytics-donut-wrap">
                <Donut percent={isCourseView ? detail?.avg ?? 0 : overallAverage} />
                <span className="analytics-donut-label">
                  {isCourseView ? 'Освоено по курсу' : 'Общее освоение'}
                </span>
              </div>

              {isCourseView ? (
                <>
                  <div className="analytics-side-section">
                    <h2 className="analytics-side-title">Слабые темы</h2>
                    {detail && detail.weak.length > 0 ? (
                      detail.weak.map((topic, index) => (
                        <div
                          className="analytics-rank-row analytics-rank-row--attention analytics-rank-row--tall"
                          key={`${topic.label}-${index}`}
                        >
                          <span className="analytics-rank-name" title={topic.label}>
                            {topic.label}
                          </span>
                          <span className="analytics-rank-value">
                            {formatPercent(topic.percent)}
                          </span>
                        </div>
                      ))
                    ) : (
                      <p className="analytics-side-empty">Недостаточно данных</p>
                    )}
                  </div>

                  <div className="analytics-side-section">
                    <h2 className="analytics-side-title">Следующий шаг</h2>
                    <div className="analytics-next-step">{recommendation}</div>
                  </div>

                  <div className="analytics-goal">
                    <div className="analytics-goal-head">
                      <span>Цель: 80%</span>
                      <span>{formatPercent(detail?.avg ?? 0)}</span>
                    </div>
                    <div className="analytics-goal-track">
                      <div
                        className="analytics-goal-fill"
                        style={{ width: `${clampPercent(detail?.avg ?? 0)}%` }}
                      />
                    </div>
                  </div>

                  <div className="analytics-side-actions">
                    <button
                      type="button"
                      className="analytics-button analytics-button--ghost"
                      onClick={showAllCourses}
                    >
                      Все курсы
                    </button>
                    <button
                      type="button"
                      className="analytics-button analytics-button--black"
                      onClick={() => navigate('/tests')}
                    >
                      Тест по ошибкам
                    </button>
                  </div>
                </>
              ) : (
                <>
                  <div className="analytics-side-section">
                    <h2 className="analytics-side-title">Лучшие курсы</h2>
                    {bestCourses.length > 0 ? (
                      bestCourses.map((group) => (
                        <div className="analytics-rank-row analytics-rank-row--best" key={group.key}>
                          <span className="analytics-rank-name" title={group.title}>
                            {group.title}
                          </span>
                          <span className="analytics-rank-value">{formatPercent(group.avg)}</span>
                        </div>
                      ))
                    ) : (
                      <p className="analytics-side-empty">Недостаточно данных</p>
                    )}
                  </div>

                  <div className="analytics-side-section">
                    <h2 className="analytics-side-title">Требуют внимания</h2>
                    {attentionCourses.length > 0 ? (
                      attentionCourses.map((group) => (
                        <div
                          className="analytics-rank-row analytics-rank-row--attention"
                          key={group.key}
                        >
                          <span className="analytics-rank-name" title={group.title}>
                            {group.title}
                          </span>
                          <span className="analytics-rank-value">{formatPercent(group.avg)}</span>
                        </div>
                      ))
                    ) : (
                      <p className="analytics-side-empty">Недостаточно данных</p>
                    )}
                  </div>

                  <div className="analytics-side-section">
                    <h2 className="analytics-side-title">Слабые темы (топ-3)</h2>
                    {weakTopics.length > 0 ? (
                      <div className="analytics-weak-list">
                        {weakTopics.map((topic, index) => (
                          <div className="analytics-weak-row" key={`${topic.label}-${index}`}>
                            <span
                              className="analytics-weak-name"
                              title={`${topic.label} · ${topic.context}`}
                            >
                              {topic.label} · {topic.context}
                            </span>
                            <span className="analytics-weak-percent">
                              {formatPercent(topic.percent)}
                            </span>
                          </div>
                        ))}
                      </div>
                    ) : (
                      <p className="analytics-side-empty">Недостаточно данных</p>
                    )}
                  </div>

                  <div className="analytics-side-actions">
                    <button
                      type="button"
                      className="analytics-button analytics-button--ghost"
                      onClick={resetAll}
                    >
                      Сбросить фильтры
                    </button>
                    <button
                      type="button"
                      className="analytics-button analytics-button--black"
                      onClick={() => navigate('/tests')}
                    >
                      Тест по слабым темам
                    </button>
                  </div>
                </>
              )}
            </div>
          </aside>
        </div>
      )}
    </div>
  );
};

export default AnalyticsPage;
