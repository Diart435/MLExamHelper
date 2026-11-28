import { useCallback } from 'react';
import { useSearchParams } from 'react-router-dom';

/**
 * Номер текущего вопроса живёт в URL: ?q=3 (нумерация с 1).
 * Плюсы: обновление страницы не сбрасывает вопрос, можно сделать ссылку
 * на конкретный вопрос (например, из результатов в разбор).
 * replace: true — «Назад» в браузере не листает вопросы по одному.
 */
export function useQuestionIndex(total: number) {
  const [params, setParams] = useSearchParams();

  const raw = parseInt(params.get('q') ?? '1', 10);
  const index = total > 0 ? Math.min(Math.max(Number.isNaN(raw) ? 1 : raw, 1), total) - 1 : 0;

  const goTo = useCallback(
    (i: number) => {
      if (i < 0 || i >= total) return;
      setParams({ q: String(i + 1) }, { replace: true });
    },
    [total, setParams],
  );

  return [index, goTo] as const;
}
