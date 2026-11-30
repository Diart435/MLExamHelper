"""Тесты отбора чанков: N чанков из M — окнами со случайными разрывами.

Модуль чистый: ни БД, ни LLM, ни сети — только арифметика по индексам.
Поэтому проверяем строгие инварианты, а не «на глаз»:

  - выбрано ровно N чанков (или все, если материал меньше);
  - индексы уникальны, по возрастанию и в границах материала;
  - выбранные чанки идут НЕ подряд: серий подряд идущих индексов не больше
    MAX_WINDOWS, иначе это не «окна», а просто префикс документа;
  - при одном сиде результат тот же, при разных — разный (тест каждый раз
    даёт другой набор вопросов по тому же материалу).
"""

from __future__ import annotations

import random

from app.services.chunk_selection import MAX_WINDOWS, select_chunk_indices


def _runs(indices: list[int]) -> list[list[int]]:
    """Разбить отсортированный список индексов на серии подряд идущих."""
    runs: list[list[int]] = []
    for i in indices:
        if runs and i == runs[-1][-1] + 1:
            runs[-1].append(i)
        else:
            runs.append([i])
    return runs


class TestBasics:
    def test_empty_material_gives_nothing(self):
        assert select_chunk_indices(0, 5, random.Random(1)) == []

    def test_material_not_bigger_than_needed_is_taken_whole(self):
        assert select_chunk_indices(10, 10, random.Random(1)) == list(range(10))
        assert select_chunk_indices(5, 30, random.Random(1)) == list(range(5))

    def test_takes_exactly_requested_number(self):
        for seed in range(20):
            indices = select_chunk_indices(800, 12, random.Random(seed))
            assert len(indices) == 12, f"seed={seed}"

    def test_indices_are_unique_sorted_and_in_range(self):
        for seed in range(20):
            indices = select_chunk_indices(800, 12, random.Random(seed))
            assert len(set(indices)) == len(indices), f"seed={seed}"
            assert indices == sorted(indices), f"seed={seed}"
            assert all(0 <= i < 800 for i in indices), f"seed={seed}"

    def test_single_question_may_come_from_anywhere(self):
        for seed in range(20):
            indices = select_chunk_indices(500, 1, random.Random(seed))
            assert len(indices) == 1
            assert 0 <= indices[0] < 500


class TestWindows:
    def test_selection_is_not_one_contiguous_run(self):
        """Иначе это не окна, а префикс документа — такое мы уже проходили."""
        for seed in range(20):
            indices = select_chunk_indices(800, 12, random.Random(seed))
            assert len(_runs(indices)) > 1, f"seed={seed}"

    def test_number_of_runs_is_bounded_by_max_windows(self):
        for seed in range(20):
            indices = select_chunk_indices(800, 12, random.Random(seed))
            assert len(_runs(indices)) <= MAX_WINDOWS, f"seed={seed}"

    def test_windows_spread_across_the_whole_document(self):
        """Выбранные чанки не должны жаться к началу материала."""
        for seed in range(20):
            indices = select_chunk_indices(800, 12, random.Random(seed))
            assert indices[-1] > 400, f"seed={seed}: {indices}"

    def test_small_request_keeps_windows_apart(self):
        """Два вопроса — это две серии, а не один блок из двух чанков."""
        for seed in range(20):
            indices = select_chunk_indices(400, 2, random.Random(seed))
            assert len(_runs(indices)) == 2, f"seed={seed}: {indices}"


class TestRandomness:
    def test_same_seed_gives_same_selection(self):
        a = select_chunk_indices(800, 12, random.Random(42))
        b = select_chunk_indices(800, 12, random.Random(42))
        assert a == b

    def test_different_seeds_give_different_selections(self):
        selections = {
            tuple(select_chunk_indices(800, 12, random.Random(seed)))
            for seed in range(10)
        }
        assert len(selections) > 1, "разные сиды должны давать разные наборы"

    def test_selection_depends_on_rng_state(self):
        """Один и тот же сид, но разное состояние генератора — разный отбор:
        отбор обязан зависеть от rng, а не от чего-то внешнего."""
        rng = random.Random(7)
        first = select_chunk_indices(800, 12, rng)
        rng.random()  # сдвигаем состояние
        second = select_chunk_indices(800, 12, rng)
        assert first != second
