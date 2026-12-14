import { useEffect, useState } from 'react';
import { testsApi, type ReviewData } from '../api/tests';

// Проверка попытки асинхронная: опрашиваем, пока бэкенд не закончит
const POLL_MS = 2000;
const MAX_POLLS = 45; // ~90 секунд

/**
 * Загружает попытку вместе с тестом и дожидается, пока ML закончит проверку.
 * attemptId === undefined — ничего не делаем (вызывающий сам решает, что показать).
 */
export function useAttemptReview(attemptId: string | undefined) {
  const [review, setReview] = useState<ReviewData | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');

  useEffect(() => {
    if (!attemptId) return;
    let cancelled = false;
    let timer: number | undefined;
    let polls = 0;

    const poll = async () => {
      try {
        const data = await testsApi.getReview(attemptId);
        if (cancelled) return;
        if (data) {
          setReview(data);
          setLoading(false);
        } else if (++polls >= MAX_POLLS) {
          setError('Проверка занимает дольше обычного. Откройте итоги чуть позже.');
          setLoading(false);
        } else {
          timer = window.setTimeout(poll, POLL_MS);
        }
      } catch {
        if (cancelled) return;
        setError('Не удалось загрузить результаты.');
        setLoading(false);
      }
    };

    poll();
    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
  }, [attemptId]);

  return { review, loading, error };
}
