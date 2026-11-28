/**
 * Нормализация и сверка коротких ответов («введите слово или число»).
 *
 * Правила (бэкенд должен реализовать ТЕ ЖЕ, иначе разбор на экране
 * будет расходиться с оценкой):
 *   1. Unicode NFKC (nbsp, полноширинные символы → обычные)
 *   2. все виды тире (‐ – — −) → «-»
 *   3. любые пробельные последовательности → один пробел, trim
 *   4. нижний регистр, «ё» → «е»
 *   5. кавычки по краям и . , ; : ! ? в конце отбрасываются
 *      (знаки +, #, ), ] не трогаем: «C++», «C#» должны остаться)
 *   6. число (3,14 / 3.14 / 03.140 / +5) приводится к каноническому виду: 3.14, 5
 *
 * ВАЖНО: правильные ответы нельзя отдавать на фронт, пока тест не завершён,
 * иначе их видно в DevTools. Оценивает бэкенд; эта функция нужна экрану
 * «Разбор», когда бэкенд уже вернул accepted-ответы завершённого теста.
 */

const DASHES = /[\u2010-\u2015\u2212]/g;
const LEADING_QUOTES = /^["'«»\u201C\u201D\u201E]+/;
const TRAILING_JUNK = /[.,;:!?"'«»\u201C\u201D\u201E]+$/;
const NUMBER = /^[+-]?\d+(?:[.,]\d+)?$/;

function canonicalNumber(s: string): string {
  const negative = s.startsWith('-');
  const [intPart, fracPart = ''] = s.replace(/^[+-]/, '').replace(',', '.').split('.');
  const int = intPart.replace(/^0+(?=\d)/, '');
  const frac = fracPart.replace(/0+$/, '');
  const body = frac ? `${int}.${frac}` : int;
  return negative && body !== '0' ? `-${body}` : body;
}

export function normalizeAnswer(raw: string): string {
  let s = raw
    .normalize('NFKC')
    .replace(DASHES, '-')
    .replace(/\s+/g, ' ')
    .trim()
    .toLowerCase()
    .replace(/ё/g, 'е');

  s = s.replace(LEADING_QUOTES, '').replace(TRAILING_JUNK, '').trim();

  return NUMBER.test(s) ? canonicalNumber(s) : s;
}

/** accepted — все допустимые варианты эталона (синонимы, «primary key» / «первичный»). */
export function isShortAnswerCorrect(userAnswer: string, accepted: string[]): boolean {
  const user = normalizeAnswer(userAnswer);
  return user !== '' && accepted.some((a) => normalizeAnswer(a) === user);
}
