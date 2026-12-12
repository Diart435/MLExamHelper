import apiClient from './client';
import { coursesApi } from './courses';

/* ===================== ТИПЫ ===================== */

// Те же значения, что и в CreateTestPage
export type QuestionType = 'single_choice' | 'multi_choice' | 'open_answer';
export type Difficulty = 'easy' | 'medium' | 'hard';
// Количество вопросов в тесте (TestAmountQuestions на бэкенде: min | medium | max)
export type AmountQuestions = 'min' | 'medium' | 'max';

export interface QuestionOption {
  id: string;
  text: string;
}

export interface TestQuestion {
  id: string;
  type: QuestionType;
  text: string;
  topic?: string;        // бэкенд не отдаёт; берём название курса, если оно есть в TestDTO
  difficulty?: Difficulty; // сложность теста целиком (TestDifficulty)
  options?: QuestionOption[]; // только для single_choice / multi_choice
}

export interface TestData {
  id: string;
  title: string;
  courseName: string;
  status?: string; // CREATING | CREATED | PASSED | ERROR (прохождение доступно только для CREATED)
  questions: TestQuestion[];
}

/** Строка списка тестов. courseId/createdAt/lastAttemptId/lastGrade бэкенд пока не отдаёт — поля необязательные. */
export interface TestListItem {
  id: string;
  title: string;
  status: string;
  difficulty?: Difficulty;
  questionCount: number | null;
  courseId?: string;
  courseName?: string;
  createdAt?: string;
  lastAttemptId?: string;
  lastGrade?: number | null;
}

// choice-вопросы хранят массив id выбранных вариантов, open_answer — строку
export type AnswerValue = string[] | string;
export type Answers = Record<string, AnswerValue>;

// --- разбор (приходит только после завершения теста) ---

export type ReviewStatus = 'correct' | 'wrong' | 'partial';

export interface ReviewQuestion extends TestQuestion {
  userAnswer: AnswerValue | null;  // null / '' / [] = вопрос пропущен
  correctOptionIds?: string[];     // choice
  acceptedAnswers?: string[];      // open_answer; [0] — основной вариант, остальные — «также принимается»
  status: ReviewStatus;            // оценку считает бэкенд
  explanation?: string;
}

export interface ReviewData {
  id: string;
  testId: string;
  title: string;
  courseName: string;
  grade: number | null;
  scorePct: number | null;
  questions: ReviewQuestion[];
}

/* ===================== ПОДПИСИ ===================== */

export const TYPE_LABEL: Record<QuestionType, string> = {
  single_choice: 'Один ответ',
  multi_choice: 'Несколько ответов',
  open_answer: 'Короткий ответ',
};

export const DIFFICULTY_LABEL: Record<Difficulty, string> = {
  easy: 'Лёгкая',
  medium: 'Средняя',
  hard: 'Сложная',
};

export const LETTERS = ['A', 'B', 'C', 'D', 'E', 'F', 'G', 'H'];

export interface SavedAttempt {
  testId: string;
  attemptId: string;
  grade: number | null;
  savedAt: number;
}

const savedAttemptKey = (testId: string) => `exam-assistant:saved-attempt:${testId}`;

export const savedAttemptStore = {
  save(data: SavedAttempt): void {
    try { localStorage.setItem(savedAttemptKey(data.testId), JSON.stringify(data)); } catch { /* квота */ }
  },
  load(testId: string): SavedAttempt | null {
    try {
      const raw = localStorage.getItem(savedAttemptKey(testId));
      return raw ? (JSON.parse(raw) as SavedAttempt) : null;
    } catch {
      return null;
    }
  },
};

/* ===================== ВРЕМЯ ПРОХОЖДЕНИЯ (localStorage) ===================== */
/* Бэкенд времени прохождения не знает: startedAt ставится в момент отправки ответов,
   а finishedAt — когда ML закончил проверку, то есть их разница это время проверки.
   Поэтому замеряем на фронте: от первого открытия теста до отправки (пауза и
   «Сохранить и выйти» тоже входят — так же, как живёт черновик ответов).
   Время хранится в этом браузере; на другом устройстве его просто не будет. */

const testStartedKey = (testId: string) => `exam-assistant:test-started:${testId}`;
const attemptSpentKey = (attemptId: string) => `exam-assistant:attempt-spent:${attemptId}`;

export const attemptTimeStore = {
  /** Вызывается при открытии теста; повторные вызовы (обновление страницы) старт не сбрасывают. */
  begin(testId: string): void {
    try {
      if (localStorage.getItem(testStartedKey(testId)) == null) {
        localStorage.setItem(testStartedKey(testId), String(Date.now()));
      }
    } catch { /* квота / приватный режим */ }
  },
  /** Фиксирует длительность попытки в секундах и сбрасывает старт (следующая попытка считается заново). */
  finish(testId: string, attemptId: string): void {
    try {
      const started = Number(localStorage.getItem(testStartedKey(testId)));
      localStorage.removeItem(testStartedKey(testId));
      if (!Number.isFinite(started) || started <= 0) return;
      const seconds = Math.max(0, Math.round((Date.now() - started) / 1000));
      localStorage.setItem(attemptSpentKey(attemptId), String(seconds));
    } catch { /* ignore */ }
  },
  /** Секунды, потраченные на попытку, или null, если время не замерялось (другое устройство и т.п.). */
  get(attemptId: string): number | null {
    try {
      const raw = localStorage.getItem(attemptSpentKey(attemptId));
      if (raw == null) return null;
      const n = Number(raw);
      return Number.isFinite(n) && n >= 0 ? n : null;
    } catch {
      return null;
    }
  },
  clearStart(testId: string): void {
    try { localStorage.removeItem(testStartedKey(testId)); } catch { /* ignore */ }
  },
};

/* ===================== ФОРМАТ БЭКЕНДА ===================== */
/* Один в один с Java: TestDTO, TestsResponse, QuestionResponse, AttemptResponse.
   Enum'ы в ответах приходят ИМЕНАМИ (CREATED, EASY), а в запросе difficulty — значением (easy). */

interface BackendTestDto {
  testId: string;
  courseId: string;
  title: string;
  amountQuestions: string | null; // фактическое число вопросов строкой
  createdAt: string;
  statusTest: string;
  difficulty: string | null;
}

interface BackendTestRow {
  testId: string;
  title: string;
  statusTest: string;
  difficulty: string | null;
  amountQuestions: string | null;
  courseId?: string;
  createdAt?: string;
  lastAttemptId?: string | null;
  lastGrade?: number | null;
}

interface BackendQuestion {
  questionId: string;
  questionOrder: number | null;
  type: string; // single_choice | multi_choice | open_answer
  text: string;
  options: string[] | null;
}

type AnswerMap = Record<string, unknown> | null;

interface BackendAnswer {
  answerId: string;
  questionId: string;
  studentAnswer: AnswerMap; // { index } | { indexes } | { text }
  isCorrect: boolean | null;
  correctAnswer: AnswerMap; // { correct_index } | { correct_indexes } | { reference_answer, explanation? }
  score: number | null;     // 0..1
  feedback: string | null;
}

interface BackendAttempt {
  attemptId: string;
  testId: string;
  status: string;           // 'processing' | 'finished'
  startedAt: string;
  finishedAt: string | null;
  scorePct: number | null;
  grade: number | null;
  answers: BackendAnswer[];
}

interface BackendPage<T> {
  content: T[];
}

/* ===================== АДАПТЕРЫ ===================== */

const lc = (v?: string | null) => (v ?? '').toLowerCase();

function toQuestionType(type: string): QuestionType {
  const t = lc(type);
  if (t === 'single_choice' || t === 'multi_choice' || t === 'open_answer') return t;
  throw new Error(`Неизвестный тип вопроса: ${type}`);
}

function toDifficulty(v?: string | null): Difficulty | undefined {
  const t = lc(v);
  return t === 'easy' || t === 'medium' || t === 'hard' ? t : undefined;
}

function mapTest(dto: BackendTestDto, questions: BackendQuestion[], courseName: string): TestData {
  return {
    id: dto.testId,
    title: dto.title,
    courseName,
    status: dto.statusTest,
    questions: [...questions]
      .sort((a, b) => (a.questionOrder ?? 0) - (b.questionOrder ?? 0))
      .map((q) => {
        const type = toQuestionType(q.type);
        return {
          id: q.questionId,
          type,
          text: q.text,
          topic: courseName || undefined,
          difficulty: toDifficulty(dto.difficulty),
          // id варианта = его индекс: ровно то, что бэкенд ждёт в index / indexes
          options: type === 'open_answer' ? undefined : (q.options ?? []).map((t, i) => ({ id: String(i), text: t })),
        };
      }),
  };
}

function mapRow(row: BackendTestRow): TestListItem {
  const count = Number.parseInt(row.amountQuestions ?? '', 10);
  return {
    id: row.testId,
    title: row.title,
    status: row.statusTest,
    difficulty: toDifficulty(row.difficulty),
    questionCount: Number.isNaN(count) ? null : count,
    courseId: row.courseId,
    createdAt: row.createdAt,
    lastAttemptId: row.lastAttemptId ?? undefined,
    lastGrade: row.lastGrade,
  };
}

/** UI-ответ → student_answer. null — вопрос без ответа: в запрос он не попадает. */
function encodeAnswer(q: TestQuestion, value: AnswerValue | undefined): Record<string, unknown> | null {
  if (q.type === 'open_answer') {
    const text = typeof value === 'string' ? value.trim() : '';
    return text ? { text } : null;
  }
  const ids = (Array.isArray(value) ? value : [])
    .map(Number)
    .filter(Number.isInteger)
    .sort((a, b) => a - b);
  if (ids.length === 0) return null;
  return q.type === 'single_choice' ? { index: ids[0] } : { indexes: ids };
}

const isInt = (v: unknown): v is number => typeof v === 'number' && Number.isInteger(v);

function decodeStudent(q: TestQuestion, m: AnswerMap): AnswerValue {
  if (q.type === 'open_answer') return typeof m?.text === 'string' ? m.text : '';
  if (q.type === 'single_choice') return isInt(m?.index) ? [String(m.index)] : [];
  return Array.isArray(m?.indexes) ? m.indexes.filter(isInt).map(String) : [];
}

function decodeCorrect(q: TestQuestion, m: AnswerMap): { ids?: string[]; accepted?: string[]; explanation?: string } {
  if (q.type === 'open_answer') {
    const ref = typeof m?.reference_answer === 'string' && m.reference_answer.trim() ? [m.reference_answer] : [];
    return { accepted: ref, explanation: typeof m?.explanation === 'string' ? m.explanation : undefined };
  }
  if (q.type === 'single_choice') return { ids: isInt(m?.correct_index) ? [String(m.correct_index)] : [] };
  return { ids: Array.isArray(m?.correct_indexes) ? m.correct_indexes.filter(isInt).map(String) : [] };
}

/**
 * Бэкенд ставит isCorrect = (score >= 0.5), поэтому для вопросов с несколькими
 * вариантами опираемся на score: полный балл — верно, неполный — частично.
 */
function statusOf(isOpen: boolean, a: BackendAnswer | undefined): ReviewStatus {
  const score = a?.score == null ? null : Number(a.score);
  if (!isOpen && score !== null) {
    return score >= 1 ? 'correct' : score > 0 ? 'partial' : 'wrong';
  }
  if (a?.isCorrect === true) return 'correct';
  return score !== null && score > 0 ? 'partial' : 'wrong';
}

function gradeOf(q: TestQuestion, a: BackendAnswer | undefined): ReviewStatus {
  return statusOf(q.type === 'open_answer', a);
}

/** Тип вопроса по форме ответа ({ text } / { reference_answer } — короткий ответ), чтобы не грузить вопросы теста. */
const isOpenAnswer = (a: BackendAnswer): boolean =>
  (a.studentAnswer != null && 'text' in a.studentAnswer) ||
  (a.correctAnswer != null && 'reference_answer' in a.correctAnswer);

function toReview(attempt: BackendAttempt, test: TestData): ReviewData {
  const byQuestion = new Map(attempt.answers.map((a) => [a.questionId, a]));
  return {
    id: attempt.attemptId,
    testId: attempt.testId,
    title: test.title,
    courseName: test.courseName,
    grade: attempt.grade,
    scorePct: attempt.scorePct,
    questions: test.questions.map((q) => {
      const a = byQuestion.get(q.id);
      const correct = decodeCorrect(q, a?.correctAnswer ?? null);
      return {
        ...q,
        userAnswer: decodeStudent(q, a?.studentAnswer ?? null),
        correctOptionIds: correct.ids,
        acceptedAnswers: correct.accepted,
        status: gradeOf(q, a),
        explanation: a?.feedback || correct.explanation || undefined,
      };
    }),
  };
}

export const testStatusMessage = (status?: string): string =>
  status === 'CREATING' ? 'Тест ещё создаётся. Загляните через минуту.'
  : status === 'ERROR' ? 'Не удалось создать этот тест. Удалите его и создайте заново.'
  : 'Этот тест пока недоступен для прохождения.';

/* ===================== ЧЕРНОВИК (localStorage) ===================== */
/* Бэкенд принимает ответы одним запросом в конце, поэтому до отправки
   ответы хранятся в браузере: переживают обновление страницы и «Сохранить и выйти». */

export interface Draft {
  answers: Answers;
  marked: string[];
}

const draftKey = (testId: string) => `exam-assistant:attempt-draft:${testId}`;

export const draftStore = {
  load(testId: string, validQuestionIds: string[]): Draft {
    const empty: Draft = { answers: {}, marked: [] };
    try {
      const raw = localStorage.getItem(draftKey(testId));
      if (!raw) return empty;
      const d = JSON.parse(raw) as Partial<Draft>;
      const ok = new Set(validQuestionIds);
      return {
        answers: Object.fromEntries(Object.entries(d.answers ?? {}).filter(([id]) => ok.has(id))),
        marked: (d.marked ?? []).filter((id) => ok.has(id)),
      };
    } catch {
      return empty;
    }
  },
  save(testId: string, draft: Draft): void {
    try { localStorage.setItem(draftKey(testId), JSON.stringify(draft)); } catch { /* квота / приватный режим */ }
  },
  /**
   * Есть ли в черновике что-то осмысленное (ответы или отметки).
   * Пустой черновик сохраняется сразу при открытии теста, поэтому одного наличия
   * записи в localStorage недостаточно, чтобы предлагать «Продолжить».
   */
  hasMeaningfulDraft(testId: string): boolean {
    try {
      const raw = localStorage.getItem(draftKey(testId));
      if (!raw) return false;
      const d = JSON.parse(raw) as Partial<Draft>;
      const hasAnswer = Object.values(d.answers ?? {}).some((value) =>
        Array.isArray(value) ? value.length > 0 : typeof value === 'string' && value.trim() !== '',
      );
      return hasAnswer || (d.marked ?? []).length > 0;
    } catch {
      return false;
    }
  },
  clear(testId: string): void {
    try { localStorage.removeItem(draftKey(testId)); } catch { /* ignore */ }
  },
};

/* ===================== ГОТОВНОСТЬ К СЕССИИ ===================== */
/* Готовность курса = верные ответы / все вопросы, созданные в тестах курса.
   Верные берём из последней попытки каждого теста. Законченная попытка не меняется,
   поэтому число верных кэшируем по attemptId: запрос за попыткой нужен один раз. */

export interface CourseReadiness {
  testsCount: number;
  correct: number;
  total: number;
  percent: number; // 0..100, целое
  attempted: number;
}

export const gradeFromPercent = (percent: number): number =>
  percent >= 90 ? 5 : percent >= 70 ? 4 : percent >= 50 ? 3 : 2;

const attemptStatsKey = (attemptId: string) => `exam-assistant:attempt-correct:${attemptId}`;

export const attemptStatsStore = {
  get(attemptId: string): number | null {
    try {
      const raw = localStorage.getItem(attemptStatsKey(attemptId));
      if (raw == null) return null;
      const n = Number(raw);
      return Number.isInteger(n) && n >= 0 ? n : null;
    } catch {
      return null;
    }
  },
  save(attemptId: string, correct: number): void {
    try { localStorage.setItem(attemptStatsKey(attemptId), String(correct)); } catch { /* квота */ }
  },
};

/** Сколько ответов попытки верны. null — попытка ещё проверяется или недоступна. */
async function correctInAttempt(attemptId: string): Promise<number | null> {
  const cached = attemptStatsStore.get(attemptId);
  if (cached != null) return cached;
  try {
    const attempt = (await apiClient.get<BackendAttempt>(`/attempts/${attemptId}`)).data;
    if (attempt.finishedAt == null) return null; // ML ещё проверяет — не кэшируем
    const correct = attempt.answers.filter((a) => statusOf(isOpenAnswer(a), a) === 'correct').length;
    attemptStatsStore.save(attemptId, correct);
    return correct;
  } catch {
    return null;
  }
}

/* ===================== API ===================== */

const fetchRows = async (params: Record<string, string | number> = {}): Promise<BackendTestRow[]> => {
  const PAGE_SIZE = 100;
  const all: BackendTestRow[] = [];
  let page = 0;
  while (page < 1000) { 
    const res = await apiClient.get<BackendPage<BackendTestRow>>('/tests', {
      params: { page, size: PAGE_SIZE, sort: 'createdAt,desc', ...params },
    });
    const rows = res.data.content ?? [];
    all.push(...rows);
    if (rows.length < PAGE_SIZE) break; 
    page += 1;
  }
  return all;
};

export const testsApi = {
  /** GET /api/tests (+ фильтр по курсу, если бэкенд не отдаёт courseId). */
  async listAll(courses: { id: string; title: string }[]): Promise<TestListItem[]> {
    const names = new Map(courses.map((c) => [c.id, c.title]));
    const named = (item: TestListItem): TestListItem => ({ ...item, courseName: item.courseId ? names.get(item.courseId) : undefined });

    const items = (await fetchRows()).map(mapRow);
    if (items.every((i) => i.courseId)) return items.map(named);

    // В TestsResponse нет courseId: узнаём курс запросами с фильтром по каждому курсу
    const perCourse = await Promise.all(
      courses.map(async (c) => (await fetchRows({ courseId: c.id })).map((r) => named({ ...mapRow(r), courseId: c.id }))),
    );
    const merged = new Map(perCourse.flat().map((i) => [i.id, i]));
    return [...merged.values()];
  },

  /** POST /api/tests → создаётся со статусом CREATING, вопросы генерирует ML. */
  async create(req: {
    courseId: string;
    title: string;
    difficulty: Difficulty;
    amountQuestions?: AmountQuestions; // бэкенд пока игнорирует, см. CreateTestRequest
    materialIds: string[];
  }): Promise<string> {
    return (await apiClient.post<{ testId: string }>('/tests', req)).data.testId;
  },

  /** DELETE /api/tests/{id} */
  async remove(testId: string): Promise<void> {
    await apiClient.delete(`/tests/${testId}`);
    attemptTimeStore.clearStart(testId);
  },

  /** GET /api/tests/{id} + GET /api/tests/{id}/questions (+ название курса). Ответов в вопросах нет. */
  async getTest(testId: string): Promise<TestData> {
    const [dto, questions] = await Promise.all([
      apiClient.get<BackendTestDto>(`/tests/${testId}`).then((r) => r.data),
      apiClient.get<BackendQuestion[]>(`/tests/${testId}/questions`).then((r) => r.data),
    ]);
    let courseName = '';
    try {
      courseName = (await coursesApi.getById(dto.courseId)).title;
    } catch {
      /* без названия курса тест всё равно можно пройти */
    }
    return mapTest(dto, questions, courseName);
  },

  /** POST /api/tests/{id}/attempts → 202 { attemptId }. Проверка идёт асинхронно. */
  async submitAttempt(test: TestData, answers: Answers): Promise<string> {
    const body = {
      answers: test.questions.flatMap((q) => {
        const studentAnswer = encodeAnswer(q, answers[q.id]);
        return studentAnswer ? [{ questionId: q.id, student_answer: studentAnswer }] : [];
      }),
    };
    const { attemptId } = (await apiClient.post<{ attemptId: string }>(`/tests/${test.id}/attempts`, body)).data;
    attemptTimeStore.finish(test.id, attemptId); // время прохождения для страницы итогов
    return attemptId;
  },

  /**
   * Готовность курса к сессии: верные ответы последних попыток / все вопросы тестов курса.
   * Тест без попытки даёт 0 верных, но его вопросы входят в знаменатель.
   */
  async courseReadiness(courseId: string): Promise<CourseReadiness> {
    const items = (await fetchRows({ courseId })).map(mapRow);
    let total = 0;
    let correct = 0;
    let attempted = 0;
    await Promise.all(
      items.map(async (item) => {
        const count = item.questionCount ?? 0;
        total += count;
        if (count === 0) return;
        const attemptId = item.lastAttemptId ?? savedAttemptStore.load(item.id)?.attemptId;
        if (!attemptId) return;
        const right = await correctInAttempt(attemptId);
        if (right != null) attempted += 1;
        correct += Math.min(right ?? 0, count); // верных не может быть больше вопросов теста
      }),
    );
    return {
      testsCount: items.length,
      correct,
      total,
      percent: total > 0 ? Math.round((correct / total) * 100) : 0,
      attempted,
    };
  },

  /** GET /api/attempts/{id}. null — ML ещё проверяет (finishedAt пуст), нужно опросить позже. */
  async getReview(attemptId: string): Promise<ReviewData | null> {
    const attempt = (await apiClient.get<BackendAttempt>(`/attempts/${attemptId}`)).data;
    if (attempt.finishedAt == null) return null;
    return toReview(attempt, await this.getTest(attempt.testId));
  },
};
