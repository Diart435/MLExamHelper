"""Тесты расчёта размера теста (services/test_size.py).

Размер теста — функция объёма материала, а не оценки модели. Объём можно
посчитать детерминированно: у PDF есть номера страниц, у остальных форматов
объём известен только в символах. Отсюда две функции: `questions_for_pages`
(страницы → число вопросов) и `pages_for_material` (объём → страницы).

Что проверяем:
  - опорные точки владельца проходят без изменения (1→3, 2→5, 5→10, 10→15,
    50→30, 100→30);
  - промежуточные значения — линейная интерполяция с округлением half-up;
  - размер зажат в границы контракта 1..30;
  - размер монотонен: больше страниц — не меньше вопросов;
  - оценка по символам (когда страниц нет) и приоритет известных страниц;
  - `MaterialVolume` — неизменяемая структура объёма материала.
"""

from __future__ import annotations

import dataclasses

import pytest

from app.contracts import MAX_QUESTIONS, MIN_QUESTIONS
from app.services.test_size import (
    CHARS_PER_PAGE,
    PAGE_QUESTION_POINTS,
    MaterialVolume,
    pages_for_material,
    questions_for_pages,
)


# ============================================================================
#  Опорные точки
# ============================================================================

class TestReferencePoints:
    """Опорные точки заданы владельцем продукта — они не «примерно»."""

    @pytest.mark.parametrize("pages,questions", [
        (1, 3), (2, 5), (5, 10), (10, 15), (50, 30), (100, 30),
    ])
    def test_reference_points_pass_unchanged(self, pages, questions):
        assert questions_for_pages(pages) == questions

    def test_reference_table_matches_module_constant(self):
        """Таблица в модуле — та же, что проверяется тестом."""
        assert PAGE_QUESTION_POINTS == ((1, 3), (2, 5), (5, 10), (10, 15), (50, 30), (100, 30))


# ============================================================================
#  Промежуточные значения — линейная интерполяция
# ============================================================================

class TestInterpolation:
    """Между опорными точками размер считается линейно, округление half-up."""

    @pytest.mark.parametrize("pages,questions", [
        (3, 7), (4, 8), (6, 11), (20, 19), (30, 23), (40, 26),
    ])
    def test_intermediate_values(self, pages, questions):
        assert questions_for_pages(pages) == questions

    def test_half_up_rounding_not_banker(self):
        """Ровно половина уходит ВВЕРХ, а не по чётности.

        На 30 страницах половина — 22.5; банковское округление дало бы 22,
        half-up даёт 23.
        """
        assert questions_for_pages(30) == 23

    def test_value_is_between_neighbouring_reference_points(self):
        """Промежуточный размер не вылезает за соседние опорные точки."""
        for pages in range(1, 50):
            n = questions_for_pages(pages)
            lower = max(q for p, q in PAGE_QUESTION_POINTS if p <= pages)
            upper = min(q for p, q in PAGE_QUESTION_POINTS if p >= pages)
            assert lower <= n <= upper, pages


# ============================================================================
#  Границы размера (1..30)
# ============================================================================

class TestClamp:
    """Размер всегда в границах контракта: MIN_QUESTIONS..MAX_QUESTIONS."""

    @pytest.mark.parametrize("pages", [0, -1, -5, -100])
    def test_non_positive_pages_give_minimum(self, pages):
        """Меньше одной страницы — считаем как одну страницу (3 вопроса)."""
        assert questions_for_pages(pages) == questions_for_pages(1) == 3

    def test_zero_pages_is_clamped_into_contract_bounds(self):
        n = questions_for_pages(0)
        assert MIN_QUESTIONS <= n <= MAX_QUESTIONS

    def test_huge_material_gives_maximum(self):
        assert questions_for_pages(1000) == MAX_QUESTIONS
        assert questions_for_pages(10_000) == MAX_QUESTIONS

    def test_plateau_after_fifty_pages(self):
        """От 50 страниц размер не растёт — это потолок контракта."""
        assert questions_for_pages(50) == questions_for_pages(100) == MAX_QUESTIONS

    @pytest.mark.parametrize("pages", list(range(0, 120)))
    def test_always_within_contract_bounds(self, pages):
        n = questions_for_pages(pages)
        assert MIN_QUESTIONS <= n <= MAX_QUESTIONS


# ============================================================================
#  Монотонность
# ============================================================================

class TestMonotonicity:
    """Больше материала — не меньше вопросов (кривая не «скачет» назад)."""

    def test_questions_never_decrease(self):
        previous = questions_for_pages(1)
        for pages in range(2, 101):
            current = questions_for_pages(pages)
            assert current >= previous, f"на {pages} страниц стало меньше вопросов"
            previous = current

    def test_questions_grow_before_the_plateau(self):
        """До плато размер в целом растёт: 50 страниц дают заметно больше,
        чем 1. Строгого роста на каждой странице нет — на плоских участках
        интерполяции (10..50 страниц) одна страница может и не добавить
        вопроса; важно, что размер не падает.
        """
        assert questions_for_pages(50) > questions_for_pages(1)
        assert questions_for_pages(30) > questions_for_pages(10)


# ============================================================================
#  pages_for_material — оценка объёма
# ============================================================================

class TestPagesForMaterial:
    """Страницы известны → берём их; иначе оцениваем по символам."""

    def test_known_pages_are_taken_as_is(self):
        assert pages_for_material(pages=6, chars=100_000) == 6

    def test_known_pages_win_over_char_estimate(self):
        """Известные страницы важнее оценки по символам: 6 страниц — это 6."""
        assert pages_for_material(pages=6, chars=100_000) == 6
        assert pages_for_material(pages=1, chars=500_000) == 1

    def test_unknown_pages_estimated_by_chars(self):
        """Страниц нет (docx/md/txt) — объём известен только в символах."""
        assert pages_for_material(pages=None, chars=CHARS_PER_PAGE * 5) == 5

    def test_char_estimate_rounds_half_up(self):
        """Полторы страницы — две (half-up), а не одна."""
        assert pages_for_material(pages=None, chars=int(CHARS_PER_PAGE * 1.5)) == 2

    def test_empty_material_is_one_page(self):
        """Пустой материал — всё же один «кусок», и по нему нужен вопрос."""
        assert pages_for_material(pages=None, chars=0) == 1

    @pytest.mark.parametrize("chars", [0, -1, -1000])
    def test_non_positive_chars_give_one_page(self, chars):
        assert pages_for_material(pages=None, chars=chars) == 1

    def test_small_material_is_one_page(self):
        """Меньше половины страницы — одна страница, а не ноль."""
        assert pages_for_material(pages=None, chars=100) == 1

    def test_zero_pages_falls_back_to_char_estimate(self):
        """`pages = 0` — это «страниц нет», а не «материал на 0 страниц»."""
        assert pages_for_material(pages=0, chars=CHARS_PER_PAGE * 3) == 3

    def test_estimate_grows_with_chars(self):
        previous = pages_for_material(pages=None, chars=0)
        for multiplier in range(1, 40):
            current = pages_for_material(pages=None, chars=CHARS_PER_PAGE * multiplier)
            assert current >= previous
            previous = current


# ============================================================================
#  MaterialVolume
# ============================================================================

class TestMaterialVolume:
    """Объём материала — неизменяемая структура из трёх полей."""

    def test_fields_are_kept(self):
        volume = MaterialVolume(pages=7, chunks=12, chars=5000)
        assert volume.pages == 7
        assert volume.chunks == 12
        assert volume.chars == 5000

    def test_pages_may_be_unknown(self):
        volume = MaterialVolume(pages=None, chunks=3, chars=100)
        assert volume.pages is None

    def test_is_frozen(self):
        """Объём материала — снимок, а не «меняемая во время расчёта» штука."""
        volume = MaterialVolume(pages=1, chunks=1, chars=1)
        with pytest.raises(dataclasses.FrozenInstanceError):
            volume.pages = 5  # type: ignore[misc]

    def test_is_dataclass_with_three_fields(self):
        fields = [f.name for f in dataclasses.fields(MaterialVolume)]
        assert fields == ["pages", "chunks", "chars"]
