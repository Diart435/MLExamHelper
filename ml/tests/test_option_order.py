"""Тесты перестановки вариантов ответа (`app/services/option_order.py`).

Зачем они: LLM ставит правильный вариант на одну и ту же позицию, и тест
можно завалить, не читая материал. Перестановка в коде убирает этот перекос,
но она обязана сохранить эталон: правильный ВАРИАНТ (его текст) после
перестановки должен остаться тем же, что и до неё, а `answer_key` — снова
указывать на него.

Что проверяем:
  - правильный текст варианта сохраняется (single_choice и multi_choice);
  - длина и множество вариантов не меняются;
  - `explanation`, `key_points`, `id`, `text` не трогаются;
  - `open_answer` остаётся нетронутым;
  - перетасовка действительно разводит позиции правильных ответов;
  - позиция правильного ответа равномерно случайна (никакого баланса);
  - перестановка детерминирована при заданном seed.
"""

from __future__ import annotations

import random

from app.contracts import TestQuestion
from app.services.option_order import shuffle_answer_options


def _single(options: list[str], correct: int) -> TestQuestion:
    """Вопрос single_choice с правильным вариантом на позиции `correct`."""
    return TestQuestion(
        id=1,
        text="Что верно?",
        type_question="single_choice",
        options=list(options),
        answer_key={"correct_index": correct, "explanation": "потому что так"},
        key_points=[],
    )


def _multi(options: list[str], correct: list[int]) -> TestQuestion:
    """Вопрос multi_choice с правильными вариантами на позициях `correct`."""
    return TestQuestion(
        id=2,
        text="Что верно?",
        type_question="multi_choice",
        options=list(options),
        answer_key={"correct_indexes": list(correct), "explanation": "потому что так"},
        key_points=[],
    )


def _open() -> TestQuestion:
    """Вопрос open_answer: вариантов нет, есть эталонный ответ."""
    return TestQuestion(
        id=3,
        text="Опишите понятие",
        type_question="open_answer",
        options=[],
        answer_key={"reference_answer": "Эталонный ответ", "explanation": "пояснение"},
        key_points=["пункт 1", "пункт 2"],
    )


# ============================================================================
#  single_choice
# ============================================================================

def test_single_choice_keeps_correct_option_text():
    """Правильный ВАРИАНТ после перестановки — тот же текст, что и до неё."""
    q = _single(["A", "B", "C", "D"], 2)
    shuffle_answer_options([q], rng=random.Random(1))

    assert q.options[q.answer_key["correct_index"]] == "C"
    assert "C" in q.options


def test_single_choice_keeps_option_count_and_set():
    """Длина и множество вариантов не меняются — только их порядок."""
    q = _single(["A", "B", "C", "D"], 0)
    before = list(q.options)
    shuffle_answer_options([q], rng=random.Random(7))

    assert len(q.options) == len(before)
    assert sorted(q.options) == sorted(before)


def test_single_choice_keeps_explanation_and_other_fields():
    """`explanation`, `key_points`, `id`, `text` — не трогаем."""
    q = _single(["A", "B", "C", "D"], 1)
    shuffle_answer_options([q], rng=random.Random(3))

    assert q.answer_key["explanation"] == "потому что так"
    assert q.key_points == []
    assert q.id == 1
    assert q.text == "Что верно?"


def test_single_choice_index_stays_in_range():
    """Индекс правильного ответа всегда попадает в диапазон вариантов."""
    q = _single(["A", "B", "C"], 0)
    shuffle_answer_options([q], rng=random.Random(11))

    assert 0 <= q.answer_key["correct_index"] < len(q.options)


def test_single_choice_with_one_option_is_skipped():
    """У одного варианта переставлять нечего — вопрос остаётся как был."""
    q = _single(["A"], 0)
    shuffle_answer_options([q], rng=random.Random(5))

    assert q.options == ["A"]
    assert q.answer_key["correct_index"] == 0


# ============================================================================
#  multi_choice
# ============================================================================

def test_multi_choice_keeps_correct_option_texts():
    """Множество правильных текстов сохраняется, количество — тоже."""
    q = _multi(["A", "B", "C", "D", "E"], [0, 2])
    shuffle_answer_options([q], rng=random.Random(2))

    correct_texts = {q.options[i] for i in q.correct_indexes()}
    assert correct_texts == {"A", "C"}
    assert len(q.correct_indexes()) == 2


def test_multi_choice_indexes_sorted_and_in_range():
    """`correct_indexes` отсортированы и лежат в диапазоне вариантов."""
    q = _multi(["A", "B", "C", "D", "E"], [1, 3])
    shuffle_answer_options([q], rng=random.Random(13))

    idx = q.answer_key["correct_indexes"]
    assert idx == sorted(idx)
    assert all(0 <= i < len(q.options) for i in idx)


def test_multi_choice_keeps_option_count_and_set():
    q = _multi(["A", "B", "C", "D", "E"], [0, 2])
    before = list(q.options)
    shuffle_answer_options([q], rng=random.Random(9))

    assert len(q.options) == len(before)
    assert sorted(q.options) == sorted(before)


def test_multi_choice_keeps_explanation_and_other_fields():
    q = _multi(["A", "B", "C", "D", "E"], [0, 2])
    shuffle_answer_options([q], rng=random.Random(4))

    assert q.answer_key["explanation"] == "потому что так"
    assert q.key_points == []
    assert q.id == 2
    assert q.text == "Что верно?"


# ============================================================================
#  open_answer
# ============================================================================

def test_open_answer_is_untouched():
    """У open_answer вариантов нет — перестановка его не трогает."""
    q = _open()
    shuffle_answer_options([q], rng=random.Random(42))

    assert q.options == []
    assert q.reference_answer() == "Эталонный ответ"
    assert q.criteria() == ["пункт 1", "пункт 2"]
    assert q.answer_key["explanation"] == "пояснение"


# ============================================================================
#  Перетасовка действительно разводит позиции
# ============================================================================

def test_shuffle_spreads_correct_positions():
    """200 вопросов с правильным ответом в позиции 0 → позиции разводятся.

    Перекос LLM («правильный ответ всегда первый») должен исчезнуть: ни одна
    позиция не собирает подавляющее большинство вопросов.
    """
    questions = [_single(["A", "B", "C", "D"], 0) for _ in range(200)]
    shuffle_answer_options(questions, rng=random.Random(2024))

    positions = [q.answer_key["correct_index"] for q in questions]
    assert any(p != 0 for p in positions), "позиции не развелись"

    counts: dict[int, int] = {}
    for p in positions:
        counts[p] = counts.get(p, 0) + 1
    assert max(counts.values()) <= len(questions) * 2 // 5, counts


def test_shuffle_spreads_multi_choice_positions():
    """То же для multi_choice: правильные варианты не сидят на первых позициях."""
    questions = [_multi(["A", "B", "C", "D"], [0, 1]) for _ in range(200)]
    shuffle_answer_options(questions, rng=random.Random(2025))

    positions = [i for q in questions for i in q.correct_indexes()]
    assert any(p != 0 for p in positions), "позиции не развелись"


# ============================================================================
#  Случайность: позиция правильного ответа равномерно случайна
# ============================================================================

def test_single_choice_position_is_uniformly_distributed():
    """Позиция правильного ответа — равномерно случайная величина.

    2000 независимых перетасовок одного вопроса: каждая из 4 позиций должна
    выпадать примерно в четверти случаев (500 ± 100 — это ~5 сигм, тест не
    должен «мигать»).
    """
    rng = random.Random(101)
    counts = [0, 0, 0, 0]
    for _ in range(2000):
        q = _single(["A", "B", "C", "D"], 0)
        shuffle_answer_options([q], rng=rng)
        counts[q.answer_key["correct_index"]] += 1

    assert all(400 <= c <= 600 for c in counts), counts


def test_guessing_first_option_gives_about_one_nth():
    """«Всегда отмечать первый вариант» даёт примерно 1/n, а не больше.

    Точно 1/n не гарантировано: при независимой случайной перестановке
    в среднем выходит 1/n, но по хвосту какая-то позиция может собрать
    больше половины правильных ответов. Зрение — именно на это: перекос
    ушёл, но случайность сохранена.
    """
    questions = [_single(["A", "B", "C", "D"], 0) for _ in range(200)]
    shuffle_answer_options(questions, rng=random.Random(102))

    guessed = sum(1 for q in questions if q.answer_key["correct_index"] == 0)
    assert 30 <= guessed <= 70, guessed


def test_multi_choice_target_sets_stay_varied():
    """Наборы правильных позиций не сводятся к одной-двум парам.

    Раскладывать позиции «по кругу» было бы проще, но тогда правильные
    варианты всегда оказывались бы одной из двух пар — и угадывающий
    «отметить варианты 0 и 2» получал бы полный балл в половине вопросов.
    """
    questions = [_multi(["A", "B", "C", "D"], [0, 1]) for _ in range(20)]
    shuffle_answer_options(questions, rng=random.Random(103))

    pairs = {tuple(q.correct_indexes()) for q in questions}
    assert len(pairs) > 2, pairs


def test_multi_choice_positions_are_uniformly_distributed():
    """Позиции правильных вариантов multi_choice — тоже равномерно случайны.

    20 вопросов по 2 правильных из 4: 40 вхождений на 4 позиции, в среднем
    по 10. Проверяем, что ни одна позиция не собрала больше трети вхождений
    (то есть перекос не воспроизводится).
    """
    questions = [_multi(["A", "B", "C", "D"], [0, 1]) for _ in range(20)]
    shuffle_answer_options(questions, rng=random.Random(104))

    counts = [0, 0, 0, 0]
    for q in questions:
        for i in q.correct_indexes():
            counts[i] += 1
    assert max(counts) <= 40 // 3 + 1, counts


def test_questions_with_different_option_counts_are_shuffled_independently():
    """Вопрос с 3 вариантами переставляется в своём пространстве позиций.

    Позиции в вопросах с 3 и с 4 вариантами — разные пространства: у
    вопроса с 3 вариантами позиции 3 просто не существует, и правильный
    ответ туда попасть не может.
    """
    three = [_single(["A", "B", "C"], 0) for _ in range(6)]
    four = [_single(["A", "B", "C", "D"], 0) for _ in range(8)]
    shuffle_answer_options(three + four, rng=random.Random(105))

    assert all(0 <= q.answer_key["correct_index"] < 3 for q in three)
    assert all(0 <= q.answer_key["correct_index"] < 4 for q in four)


# ============================================================================
#  Детерминированность
# ============================================================================

def test_same_seed_gives_same_result():
    """Два прогона с одинаковым seed дают одинаковый порядок вариантов."""
    first = [_single(["A", "B", "C", "D"], 0), _multi(["A", "B", "C", "D"], [0, 2])]
    second = [_single(["A", "B", "C", "D"], 0), _multi(["A", "B", "C", "D"], [0, 2])]

    shuffle_answer_options(first, rng=random.Random(42))
    shuffle_answer_options(second, rng=random.Random(42))

    assert [q.options for q in first] == [q.options for q in second]
    assert [q.answer_key for q in first] == [q.answer_key for q in second]


def test_different_seed_gives_different_result():
    """Разные seed → разная перестановка (иначе перетасовка бессмысленна)."""
    first = [_single(["A", "B", "C", "D"], 0)]
    second = [_single(["A", "B", "C", "D"], 0)]

    shuffle_answer_options(first, rng=random.Random(1))
    shuffle_answer_options(second, rng=random.Random(2))

    assert [q.options for q in first] != [q.options for q in second]
