"""Тесты планировщика ТЕМ теста (services/test_planner.py).

Планировщик отвечает ДО генерации: по каким темам спросить известное число
вопросов. Размер он НЕ выбирает — число приходит от пользователя
(`CreateTestTask.num_questions`), поэтому у планировщика в схеме ответа нет
поля `num_questions`, а в ответе модели это поле просто игнорируется.

Планировщик работает по **ровно N выбранных блоков** и отвечает **ровно N тем**:
тема *i* — к блоку *i*. Отсюда главное в схеме: `minItems = maxItems = N`.

Проверяем:
  - размер берётся ИЗ КОДА: `plan_test(llm, digest, N)` возвращает план на N
    вопросов, даже если модель ответила «num_questions: 99»;
  - `TestPlan.from_dict(d, N)` берёт N из аргумента и клампит его в 1..30;
  - схема ответа модели требует ровно N тем и не содержит второго источника
    правды о размере;
  - промпт планировщика просит тему на каждый блок и не содержит старых
    фраз про «посчитай факты» / «если фактов 40 — верни 30»;
  - retry планировщика: невалидный ответ → ещё одна попытка, и после
    исчерпания попыток — RuntimeError;
  - деградированный формат (`{"topic": ..., "count": N}`) всё ещё разворачивается
    в N тем.

Здесь мок не подменяет `chat_json` целиком — подменяется только сырой вызов
`_chat_once_raw`, чтобы проверить и retry из LLMClient, и схему, которая
уходит провайдеру.
"""

from __future__ import annotations

import json

import pytest

from app.contracts import MAX_QUESTIONS, MIN_QUESTIONS
from app.services.llm import MAX_TOKENS_PLAN, LLMClient
from app.services.test_planner import (
    TestPlan,
    _plan_schema,
    plan_test,
)


def _make_llm(responses) -> LLMClient:
    """LLMClient без сети: `_chat_once_raw` отдаёт заранее заданные ответы."""
    llm = LLMClient.__new__(LLMClient)
    llm._model = "fake"
    llm._client = None
    llm.requests = []  # type: ignore[attr-defined]
    it = iter(responses)

    async def fake_raw(system_prompt, user_message, *, fmt="plain", schema=None, max_tokens=None, attempt=""):
        llm.requests.append({
            "fmt": fmt, "schema": schema,
            "system": system_prompt, "user": user_message,
            "max_tokens": max_tokens,
        })
        item = next(it)
        if isinstance(item, Exception):
            raise item
        return item

    llm._chat_once_raw = fake_raw  # type: ignore[method-assign]
    return llm


def _flat(*topics: str) -> str:
    """Ответ планировщика: плоский список тем, по одной на блок."""
    return json.dumps({"topics": list(topics)}, ensure_ascii=False)


def _grouped(*pairs: tuple[str, int]) -> str:
    """Деградированный ответ: темы с количеством вопросов на каждую."""
    return json.dumps(
        {"topics": [{"topic": name, "count": count} for name, count in pairs]},
        ensure_ascii=False,
    )


# ============================================================================
# TestPlan — валидация ответа планировщика
# ============================================================================

class TestPlanValidation:
    """Размер приходит из аргумента — ответ модели на него не влияет."""

    def test_size_comes_from_argument(self):
        plan = TestPlan.from_dict(
            {"topics": ["т1", "т2", "т3"]}, 3,
        )
        assert plan.num_questions == 3
        assert len(plan.topics) == 3

    def test_model_num_questions_is_ignored(self):
        """Поле `num_questions` в ответе модели — не источник правды."""
        plan = TestPlan.from_dict(
            {"num_questions": 99, "topics": ["т1", "т2", "т3"]}, 3,
        )
        assert plan.num_questions == 3
        assert len(plan.topics) == 3

    def test_model_num_questions_cannot_shrink_the_test(self):
        """Даже если модель ответила «num_questions: 1», план остаётся на N."""
        plan = TestPlan.from_dict(
            {"num_questions": 1, "topics": ["т1", "т2", "т3"]}, 3,
        )
        assert plan.num_questions == 3
        assert len(plan.topics) == 3

    def test_topics_count_must_match_num_questions(self):
        """Тем должно быть ровно N — иначе ValueError (ретрай LLM)."""
        with pytest.raises(ValueError, match="topics count"):
            TestPlan.from_dict({"topics": ["одна тема"]}, 5)

    def test_extra_topics_are_truncated(self):
        plan = TestPlan.from_dict({"topics": ["а", "б", "в"]}, 2)
        assert plan.topics == ["а", "б"]

    def test_minimum_is_one_question(self):
        plan = TestPlan.from_dict({"topics": ["тема"]}, MIN_QUESTIONS)
        assert plan.num_questions == 1

    def test_empty_topic_raises(self):
        with pytest.raises(ValueError, match="topics must not be empty"):
            TestPlan.from_dict({"topics": ["тема", "   "]}, 2)

    def test_topics_must_be_list(self):
        with pytest.raises(ValueError, match="topics must be a list"):
            TestPlan.from_dict({"topics": "тема"}, 1)

    def test_empty_topics_list_raises(self):
        with pytest.raises(ValueError, match="topics must not be empty"):
            TestPlan.from_dict({"topics": []}, 3)


# ============================================================================
# Границы размера: 1..30, размер из кода
# ============================================================================

class TestQuestionCountBounds:
    """Размер приходит из кода, но границы контракта (1..30) соблюдаются."""

    def test_size_below_minimum_is_clamped(self):
        """Объём посчитан неудачно — размер всё равно не меньше одного."""
        plan = TestPlan.from_dict({"topics": ["тема"]}, 0)
        assert plan.num_questions == MIN_QUESTIONS

    def test_negative_size_is_clamped(self):
        plan = TestPlan.from_dict({"topics": ["тема"]}, -5)
        assert plan.num_questions == MIN_QUESTIONS

    def test_size_above_maximum_is_clamped(self):
        """Свыше 30 вопросов не делаем: это потолок контракта."""
        plan = TestPlan.from_dict({"topics": ["т"] * (MAX_QUESTIONS + 1)}, 99)
        assert plan.num_questions == MAX_QUESTIONS
        assert len(plan.topics) == MAX_QUESTIONS

    def test_model_size_cannot_exceed_maximum(self):
        """Модель ответила 45, код посчитал 10 — побеждает код, но и он
        зажат в границы."""
        plan = TestPlan.from_dict(
            {"num_questions": 45, "topics": ["т"] * 45}, 10,
        )
        assert plan.num_questions == 10
        assert len(plan.topics) == 10

    def test_small_size_is_kept(self):
        """Маленький материал — маленький тест, добивать нечем."""
        plan = TestPlan.from_dict({"topics": ["а", "б", "в"]}, 3)
        assert plan.num_questions == 3
        assert len(plan.topics) == 3

    def test_thirty_questions_give_thirty_topics(self):
        plan = TestPlan.from_dict({"topics": ["т"] * MAX_QUESTIONS}, MAX_QUESTIONS)
        assert plan.num_questions == MAX_QUESTIONS
        assert len(plan.topics) == MAX_QUESTIONS


# ============================================================================
# plan_test — вызов LLM
# ============================================================================

class TestPlanTest:
    @pytest.mark.asyncio
    async def test_returns_plan(self):
        llm = _make_llm([_flat("тема 1", "тема 2", "тема 3", "тема 4", "тема 5")])
        plan = await plan_test(llm, digest="текст материала", num_questions=5)
        assert plan.num_questions == 5
        assert plan.topics[0] == "тема 1"
        assert len(plan.topics) == 5

    @pytest.mark.asyncio
    async def test_topic_order_is_preserved(self):
        """Тема *i* — к блоку *i*: порядок ответа = порядок блоков."""
        topics = [f"тема {i}" for i in range(6)]
        llm = _make_llm([_flat(*topics)])
        plan = await plan_test(llm, digest="текст материала", num_questions=6)
        assert plan.topics == topics

    @pytest.mark.asyncio
    async def test_size_comes_from_code_not_from_model(self):
        """Модель ответила 20, код посчитал 6 — план на 6 вопросов."""
        llm = _make_llm([json.dumps({
            "num_questions": 20,
            "topics": ["т"] * 6,
        })])
        plan = await plan_test(llm, digest="текст материала", num_questions=6)
        assert plan.num_questions == 6
        assert len(plan.topics) == 6

    @pytest.mark.asyncio
    async def test_uses_json_schema(self):
        llm = _make_llm([_flat("тема")])
        await plan_test(llm, digest="текст материала", num_questions=1)
        assert llm.requests[0]["fmt"] == "json_schema"
        assert llm.requests[0]["schema"] == _plan_schema(1)

    @pytest.mark.asyncio
    async def test_schema_has_no_num_questions_field(self):
        """В схеме ответа модели нет поля размера — планировщику оно не подлежит."""
        llm = _make_llm([_flat("тема")])
        await plan_test(llm, digest="текст материала", num_questions=1)
        schema = llm.requests[0]["schema"]
        assert "num_questions" not in schema["properties"]
        assert schema["required"] == ["topics"]

    @pytest.mark.asyncio
    async def test_digest_goes_to_llm(self):
        llm = _make_llm([_flat("тема")])
        await plan_test(llm, digest="текст материала", num_questions=1)
        request = llm.requests[0]
        assert "текст материала" in request["user"]

    @pytest.mark.asyncio
    async def test_required_number_goes_to_llm(self):
        """Планировщик знает, на сколько вопросов нужны темы."""
        llm = _make_llm([_flat(*[f"т{i}" for i in range(7)])])
        await plan_test(llm, digest="текст материала", num_questions=7)
        request = llm.requests[0]
        assert "7" in request["user"]
        assert "7" in request["system"]

    @pytest.mark.asyncio
    async def test_difficulty_does_not_affect_prompt(self):
        """Сложность на размер не влияет: планировщик о ней не знает."""
        llm = _make_llm([_flat("тема")])
        await plan_test(llm, digest="текст материала", num_questions=1)
        system = llm.requests[0]["system"]
        assert "сложност" not in system.lower()
        assert "hard" not in system.lower()

    @pytest.mark.asyncio
    async def test_retries_on_invalid_plan(self):
        """Пустой список тем → LLMClient повторяет с уточнением."""
        llm = _make_llm([
            json.dumps({"topics": []}),
            _flat(*[f"т{i}" for i in range(5)]),
        ])
        plan = await plan_test(llm, digest="текст материала", num_questions=5)
        assert plan.num_questions == 5
        assert len(llm.requests) == 2
        assert "предыдущий ответ был невалидным" in llm.requests[1]["system"]

    @pytest.mark.asyncio
    async def test_raises_after_retries(self):
        """Все ответы невалидны → RuntimeError, а не план «на глаз»."""
        bad = json.dumps({"topics": []})
        llm = _make_llm([bad, bad, bad])
        with pytest.raises(RuntimeError, match="chat_json failed"):
            await plan_test(llm, digest="текст материала", num_questions=5)

    @pytest.mark.asyncio
    async def test_planner_does_not_write_questions(self):
        """Планировщик не генерирует вопросы — только называет темы."""
        llm = _make_llm([_flat("тема 1", "тема 2")])
        await plan_test(llm, digest="текст материала", num_questions=2)
        assert "НЕ писать вопросы" in llm.requests[0]["system"]

    @pytest.mark.asyncio
    async def test_small_token_budget(self):
        """Ответ планировщика маленький — свой бюджет токенов."""
        llm = _make_llm([_flat("тема")])
        await plan_test(llm, digest="текст материала", num_questions=1)
        assert llm.requests[0]["max_tokens"] == MAX_TOKENS_PLAN


# ============================================================================
#  Схема ответа: ровно N тем
# ============================================================================

class TestPlanSchema:
    """Схема планировщика — только `topics`, никакого `num_questions`."""

    def test_schema_has_no_num_questions_property(self):
        schema = _plan_schema(5)
        assert "num_questions" not in schema["properties"]

    def test_schema_requires_only_topics(self):
        schema = _plan_schema(5)
        assert schema["required"] == ["topics"]
        assert schema["additionalProperties"] is False

    @pytest.mark.parametrize("n", [1, 5, 12, MAX_QUESTIONS])
    def test_topics_count_is_exactly_n(self, n):
        """minItems = maxItems = N: constrained decoding не даст вернуть
        другое число тем."""
        topics = _plan_schema(n)["properties"]["topics"]
        assert topics["minItems"] == n
        assert topics["maxItems"] == n

    def test_topics_items_are_plain_strings(self):
        """Тема — строка, а не объект `{topic, count}`."""
        items = _plan_schema(5)["properties"]["topics"]["items"]
        assert items == {"type": "string"}

    def test_schema_is_clamped_to_contract_bounds(self):
        assert _plan_schema(0)["properties"]["topics"]["minItems"] == MIN_QUESTIONS
        assert _plan_schema(99)["properties"]["topics"]["maxItems"] == MAX_QUESTIONS

    @pytest.mark.asyncio
    async def test_schema_sent_to_provider_has_exact_count(self):
        """Провайдер получает схему с точным числом тем."""
        llm = _make_llm([_flat(*[f"т{i}" for i in range(12)])])
        await plan_test(llm, digest="текст материала", num_questions=12)
        topics = llm.requests[0]["schema"]["properties"]["topics"]
        assert topics["minItems"] == 12
        assert topics["maxItems"] == 12


# ============================================================================
#  Промпт планировщика
# ============================================================================

class TestPlannerPrompt:
    """Промпт просит ТЕМУ на каждый блок, а не «посчитай факты»."""

    @pytest.mark.asyncio
    async def test_prompt_contains_required_number(self):
        llm = _make_llm([_flat(*[f"т{i}" for i in range(12)])])
        await plan_test(llm, digest="текст материала", num_questions=12)
        system = llm.requests[0]["system"]
        assert "12" in system

    @pytest.mark.asyncio
    async def test_prompt_has_no_old_facts_phrases(self):
        """Старых фраз про «посчитай факты» и «фактов 40 — верни 30» в
        промпте больше нет: размер задаёт пользователь."""
        llm = _make_llm([_flat("тема")])
        await plan_test(llm, digest="текст материала", num_questions=1)
        system = llm.requests[0]["system"]
        assert "Если фактов 40 — верни 30" not in system
        assert "посчитай факты" not in system.lower()
        assert "Добивать число выдуманными фактами нельзя" not in system

    @pytest.mark.asyncio
    async def test_prompt_does_not_ask_to_count_facts(self):
        llm = _make_llm([_flat("тема")])
        await plan_test(llm, digest="текст материала", num_questions=1)
        system = llm.requests[0]["system"]
        assert "факт" not in system.lower()

    @pytest.mark.asyncio
    async def test_prompt_asks_one_topic_per_block(self):
        """Главное нового: тема на каждый блок, порядок совпадает."""
        llm = _make_llm([_flat("тема 1", "тема 2")])
        await plan_test(llm, digest="текст материала", num_questions=2)
        system = llm.requests[0]["system"]
        assert "блок" in system.lower()
        assert "ровно 2" in system
        assert '"topics": [' in system

    @pytest.mark.asyncio
    async def test_prompt_has_no_grouped_format(self):
        """Сгруппированный формат больше не просим: одна тема — один блок."""
        llm = _make_llm([_flat("тема 1", "тема 2")])
        await plan_test(llm, digest="текст материала", num_questions=2)
        system = llm.requests[0]["system"]
        assert "count" not in system
        assert "3-4 вопроса" not in system

    @pytest.mark.asyncio
    async def test_prompt_says_planner_does_not_choose_size(self):
        """Планировщик прямо говорит: размер задан, выбираем только темы."""
        llm = _make_llm([_flat("тема")])
        await plan_test(llm, digest="текст материала", num_questions=1)
        system = llm.requests[0]["system"]
        assert "НЕ писать вопросы" in system


# ============================================================================
#  Деградированный формат: тема + количество вопросов на неё
# ============================================================================

class TestGroupedFallback:
    """Если провайдер не поддержал json_schema и ответил старым форматом,
    план всё равно собирается: темы разворачиваются в N штук.

    Арифметику (сколько вопросов досталось каждой теме) считает код, а не LLM:
    список `topics` разворачивается в список длиной ровно `num_questions`, где
    тема повторяется столько раз, сколько ей досталось вопросов.
    """

    def test_grouped_topics_expand_to_num_questions(self):
        plan = TestPlan.from_dict({
            "topics": [
                {"topic": "Сортировка", "count": 4},
                {"topic": "Хеш-таблицы", "count": 3},
            ],
        }, 7)
        assert len(plan.topics) == 7
        assert plan.topics == [
            "Сортировка", "Сортировка", "Сортировка", "Сортировка",
            "Хеш-таблицы", "Хеш-таблицы", "Хеш-таблицы",
        ]

    def test_thirty_questions_give_eight_topics_in_groups(self):
        """Заказчик: ~8 тем по 3-4 вопроса на 30 вопросов."""
        plan = TestPlan.from_dict({
            "topics": [
                {"topic": f"тема {i}", "count": 4 if i < 6 else 3}
                for i in range(8)
            ],
        }, 30)
        assert len(plan.topics) == 30
        assert len(set(plan.topics)) == 8
        counts = {t: plan.topics.count(t) for t in set(plan.topics)}
        # Сумма count'ов = 30 = числу вопросов, поэтому распределение точное:
        # шесть тем по 4 вопроса и две по 3.
        assert sorted(counts.values()) == [3, 3, 4, 4, 4, 4, 4, 4]

    def test_sum_not_equal_to_num_questions_is_normalised(self):
        """Сумма count'ов не совпала с числом вопросов — план всё равно верный."""
        plan = TestPlan.from_dict({
            "topics": [
                {"topic": "А", "count": 4},
                {"topic": "Б", "count": 4},
            ],
        }, 10)
        assert len(plan.topics) == 10
        assert plan.topics.count("А") == 5
        assert plan.topics.count("Б") == 5

    def test_sum_greater_than_num_questions_is_normalised(self):
        """count'ов больше, чем вопросов, — лишнее срезается."""
        plan = TestPlan.from_dict({
            "topics": [
                {"topic": "А", "count": 5},
                {"topic": "Б", "count": 5},
            ],
        }, 6)
        assert len(plan.topics) == 6
        assert plan.topics.count("А") == 3
        assert plan.topics.count("Б") == 3

    @pytest.mark.parametrize("bad_count", [0, -3, "мусор", None, 1.7])
    def test_invalid_count_does_not_break_plan(self, bad_count):
        """count = 0 или мусор — тема не ломает план: план всё равно на N вопросов."""
        plan = TestPlan.from_dict({
            "topics": [
                {"topic": "А", "count": bad_count},
                {"topic": "Б", "count": 2},
            ],
        }, 4)
        assert len(plan.topics) == 4
        assert set(plan.topics) <= {"А", "Б"}
        assert "А" in plan.topics

    def test_topic_without_name_is_dropped(self):
        """Тема без названия (пустая или без поля topic) — отбрасывается."""
        plan = TestPlan.from_dict({
            "topics": [
                {"topic": "", "count": 3},
                {"count": 2},
                {"topic": "   ", "count": 1},
                {"topic": "Нормальная", "count": 3},
            ],
        }, 3)
        assert len(plan.topics) == 3
        assert set(plan.topics) == {"Нормальная"}

    def test_duplicate_topics_are_merged(self):
        """Точные дубли названий объединяются (count'ы суммируются).

        После объединения две темы с весами 4 и 2 на 6 вопросов: метод
        наибольших остатков даёт по 3 каждой (веса пропорциональны).
        """
        plan = TestPlan.from_dict({
            "topics": [
                {"topic": "Сортировка", "count": 2},
                {"topic": "Сортировка", "count": 2},
                {"topic": "Стек", "count": 2},
            ],
        }, 6)
        assert len(plan.topics) == 6
        assert set(plan.topics) == {"Сортировка", "Стек"}
        assert plan.topics.count("Сортировка") == 3
        assert plan.topics.count("Стек") == 3

    def test_all_topics_dropped_raises(self):
        """Не осталось ни одной темы — ValueError, как и на пустых темах."""
        with pytest.raises(ValueError, match="topics must not be empty"):
            TestPlan.from_dict({
                "topics": [{"topic": "", "count": 3}],
            }, 3)

    def test_old_format_with_wrong_length_raises(self):
        """Формат с неверной длиной — по-прежнему ValueError."""
        with pytest.raises(ValueError, match="topics count"):
            TestPlan.from_dict({"topics": ["а", "б"]}, 5)

    @pytest.mark.asyncio
    async def test_plan_test_accepts_grouped_topics(self):
        """Планировщик отдаёт новый формат — план собирается и разворачивается."""
        llm = _make_llm([_grouped(("тема 1", 4), ("тема 2", 4))])
        plan = await plan_test(llm, digest="текст материала", num_questions=8)
        assert plan.num_questions == 8
        assert len(plan.topics) == 8
        assert plan.topics.count("тема 1") == 4
        assert plan.topics.count("тема 2") == 4

    @pytest.mark.asyncio
    async def test_topics_expand_to_exactly_requested_size(self):
        """Развёртка даёт ровно N вопросов — ни больше, ни меньше."""
        llm = _make_llm([_grouped(("тема 1", 3), ("тема 2", 3), ("тема 3", 3))])
        plan = await plan_test(llm, digest="текст материала", num_questions=9)
        assert len(plan.topics) == 9
