"""Тесты сбора фактов по документу (services/test_facts.py).

Модуль решает одну задачу — собрать проверяемые факты по ВСЕМУ документу,
а не по первым N чанкам. Отсюда требования к тестам:

  - пачки режутся по `batch_size`, и число вызовов LLM равно
    ceil(len(chunks) / batch_size);
  - метка блока-источника проверяется: чужой или выдуманный `chunk_ref`
    отбрасывается, а не тащит за собой остальные факты пачки;
  - падение LLM на одной пачке не роняет остальные;
  - ни одного факта — RuntimeError (генератору нечего превращать в вопросы);
  - темы повторяются (3–4 вопроса на тему) и в финале не стоят рядом.

Здесь мок не подменяет `chat_json` целиком — подменяется только сырой вызов
`_chat_once_raw`, как в `test_test_planner.py`: так проверяются и ретраи
LLMClient, и схема, которая уходит провайдеру.
"""

from __future__ import annotations

import json
import random

import pytest
from loguru import logger

from app.contracts import MAX_QUESTIONS
from app.services.llm import LLMClient
from app.services.rag import ChunkRef
from app.services.test_facts import (
    Fact,
    FactSet,
    collect_facts,
)


def _capture_logs():
    """Контекстный менеджер, собирающий записи loguru.

    `caplog` из pytest ловит только stdlib `logging`, а модуль пишет через
    loguru — поэтому подключаем свой sink и снимаем его по выходе.
    """
    from contextlib import contextmanager

    @contextmanager
    def _ctx():
        records: list[str] = []
        sink_id = logger.add(records.append, level="WARNING")
        try:
            yield records
        finally:
            logger.remove(sink_id)

    return _ctx()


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


def _chunks(n: int, prefix: str = "C") -> list[ChunkRef]:
    """n чанков с метками C1..Cn и осмысленным текстом."""
    return [
        ChunkRef(
            ref=f"{prefix}{i + 1}",
            chunk_id=f"uuid-{prefix}{i + 1}",
            text=f"Блок {prefix}{i + 1}: содержание про определение и правило номер {i + 1}.",
        )
        for i in range(n)
    ]


def _answer(facts: list[dict]) -> str:
    """Готовый JSON-ответ map-фазы."""
    return json.dumps({"facts": facts}, ensure_ascii=False)


def _spread_facts(topics: list[str], per_topic: int, refs: list[str]) -> list[dict]:
    """По `per_topic` фактов на каждую тему; метки блоков — по кругу из refs."""
    out: list[dict] = []
    for t_idx, topic in enumerate(topics):
        for k in range(per_topic):
            ref = refs[(t_idx * per_topic + k) % len(refs)]
            out.append({
                "fact": f"Факт по теме «{topic}» №{k + 1}",
                "chunk_ref": ref,
                "topic": topic,
            })
    return out


# ============================================================================
#  Fact / FactSet — базовые конструкции
# ============================================================================

class TestFactDataclass:
    def test_from_dict_builds_fact(self):
        fact = Fact.from_dict({"fact": "Вода кипит при 100°C", "chunk_ref": "C7", "topic": "Физика"})
        assert fact.text == "Вода кипит при 100°C"
        assert fact.chunk_ref == "C7"
        assert fact.topic == "Физика"

    def test_from_dict_strips_whitespace(self):
        fact = Fact.from_dict({"fact": "  текст  ", "chunk_ref": " C1 ", "topic": " Тема "})
        assert fact.text == "текст"
        assert fact.chunk_ref == "C1"
        assert fact.topic == "Тема"

    def test_empty_text_raises(self):
        with pytest.raises(ValueError):
            Fact.from_dict({"fact": "   ", "chunk_ref": "C1", "topic": "Тема"})

    def test_empty_topic_raises(self):
        with pytest.raises(ValueError):
            Fact.from_dict({"fact": "факт", "chunk_ref": "C1", "topic": ""})

    def test_factset_topics_match_facts(self):
        facts = [Fact(text="а", chunk_ref="C1", topic="Т1")]
        fs = FactSet(facts=facts, topics=[f.topic for f in facts])
        assert len(fs.topics) == len(fs.facts)
        assert fs.topics[0] == "Т1"


# ============================================================================
#  collect_facts — сбор по пачкам
# ============================================================================

class TestCollectFacts:
    @pytest.mark.asyncio
    async def test_collects_facts_from_several_batches(self):
        chunks = _chunks(6)
        llm = _make_llm([
            _answer([{"fact": "факт 1", "chunk_ref": "C1", "topic": "Тема 1"}]),
            _answer([{"fact": "факт 2", "chunk_ref": "C4", "topic": "Тема 2"}]),
            _answer([{"fact": "факт 3", "chunk_ref": "C6", "topic": "Тема 3"}]),
        ])
        result = await collect_facts(llm, chunks, batch_size=2, rng=random.Random(1))
        assert len(result.facts) == 3
        assert len(result.topics) == len(result.facts)
        assert {f.text for f in result.facts} == {"факт 1", "факт 2", "факт 3"}

    @pytest.mark.asyncio
    async def test_batch_size_respected_number_of_calls(self):
        chunks = _chunks(10)
        llm = _make_llm([_answer([]) for _ in range(10)])
        with pytest.raises(RuntimeError):
            await collect_facts(llm, chunks, batch_size=3, rng=random.Random(1))
        # ceil(10 / 3) = 4 вызова
        assert len(llm.requests) == 4

    @pytest.mark.asyncio
    async def test_single_batch_when_chunks_less_than_batch_size(self):
        chunks = _chunks(3)
        llm = _make_llm([_answer([
            {"fact": "факт", "chunk_ref": "C2", "topic": "Тема"},
        ])])
        result = await collect_facts(llm, chunks, batch_size=24, rng=random.Random(1))
        assert len(llm.requests) == 1
        assert len(result.facts) == 1

    @pytest.mark.asyncio
    async def test_uses_json_schema_with_refs_enum(self):
        chunks = _chunks(4)
        llm = _make_llm([_answer([
            {"fact": "факт", "chunk_ref": "C1", "topic": "Тема"},
        ])])
        await collect_facts(llm, chunks, batch_size=4, rng=random.Random(1))
        request = llm.requests[0]
        assert request["fmt"] == "json_schema"
        enum = request["schema"]["properties"]["facts"]["items"]["properties"]["chunk_ref"]["enum"]
        assert enum == ["C1", "C2", "C3", "C4"]

    @pytest.mark.asyncio
    async def test_prompt_forbids_service_text(self):
        """Служебный текст (шапки, оглавление, номера страниц) фактом не считается."""
        chunks = _chunks(2)
        llm = _make_llm([_answer([
            {"fact": "факт", "chunk_ref": "C1", "topic": "Тема"},
        ])])
        await collect_facts(llm, chunks, batch_size=2, rng=random.Random(1))
        system = llm.requests[0]["system"]
        assert "служебного текста" in system
        assert "оглавление" in system
        assert "Не выдумывай" in system

    @pytest.mark.asyncio
    async def test_chunk_texts_go_to_llm(self):
        chunks = _chunks(2)
        llm = _make_llm([_answer([
            {"fact": "факт", "chunk_ref": "C1", "topic": "Тема"},
        ])])
        await collect_facts(llm, chunks, batch_size=2, rng=random.Random(1))
        user = llm.requests[0]["user"]
        assert "[C1]" in user
        assert "Блок C1" in user
        assert "[C2]" in user

    @pytest.mark.asyncio
    async def test_max_facts_is_respected(self):
        chunks = _chunks(24)
        topics = [f"Тема {i}" for i in range(12)]
        llm = _make_llm([_answer(_spread_facts(topics, 4, [f"C{i + 1}" for i in range(24)]))])
        result = await collect_facts(llm, chunks, batch_size=24, max_facts=10, rng=random.Random(1))
        assert len(result.facts) <= 10
        assert len(result.topics) == len(result.facts)

    @pytest.mark.asyncio
    async def test_max_facts_default_is_max_questions(self):
        chunks = _chunks(24)
        topics = [f"Тема {i}" for i in range(10)]
        llm = _make_llm([_answer(_spread_facts(topics, 5, [f"C{i + 1}" for i in range(24)]))])
        result = await collect_facts(llm, chunks, batch_size=24, rng=random.Random(1))
        assert len(result.facts) <= MAX_QUESTIONS


# ============================================================================
#  Проверка метки блока-источника
# ============================================================================

class TestChunkRefValidation:
    @pytest.mark.asyncio
    async def test_ref_outside_enum_is_dropped(self):
        """Метка не из enum'а схемы отбрасывается, остальные факты пачки — нет."""
        chunks = _chunks(2)
        llm = _make_llm([_answer([
            {"fact": "хороший факт", "chunk_ref": "C1", "topic": "Тема 1"},
            {"fact": "плохой факт", "chunk_ref": "C999", "topic": "Тема 2"},
        ])])
        result = await collect_facts(llm, chunks, batch_size=2, rng=random.Random(1))
        assert [f.text for f in result.facts] == ["хороший факт"]
        assert all(f.chunk_ref == "C1" for f in result.facts)

    @pytest.mark.asyncio
    async def test_ref_from_another_batch_is_dropped(self):
        """Метка из чужой пачки в эту пачку не попадает."""
        chunks = _chunks(4)
        llm = _make_llm([
            _answer([
                {"fact": "из своей пачки", "chunk_ref": "C1", "topic": "Тема 1"},
                {"fact": "из чужой пачки", "chunk_ref": "C4", "topic": "Тема 2"},
            ]),
            _answer([
                {"fact": "из своей пачки 2", "chunk_ref": "C3", "topic": "Тема 3"},
            ]),
        ])
        result = await collect_facts(llm, chunks, batch_size=2, rng=random.Random(1))
        texts = {f.text for f in result.facts}
        assert "из своей пачки" in texts
        assert "из своей пачки 2" in texts
        assert "из чужой пачки" not in texts
        assert all(f.chunk_ref in {"C1", "C3"} for f in result.facts)

    @pytest.mark.asyncio
    async def test_bad_ref_does_not_trigger_retry(self):
        """Один мусорный факт не должен стоить нам остальных фактов пачки."""
        chunks = _chunks(2)
        llm = _make_llm([_answer([
            {"fact": "хороший", "chunk_ref": "C1", "topic": "Тема 1"},
            {"fact": "плохой", "chunk_ref": "XYZ", "topic": "Тема 2"},
        ])])
        result = await collect_facts(llm, chunks, batch_size=2, rng=random.Random(1))
        assert len(llm.requests) == 1
        assert len(result.facts) == 1

    @pytest.mark.asyncio
    async def test_facts_keep_their_block_label(self):
        chunks = _chunks(3)
        llm = _make_llm([_answer([
            {"fact": "факт C2", "chunk_ref": "C2", "topic": "Тема"},
        ])])
        result = await collect_facts(llm, chunks, batch_size=3, rng=random.Random(1))
        assert result.facts[0].chunk_ref == "C2"


# ============================================================================
#  Устойчивость к сбоям LLM
# ============================================================================

class TestLlmFailures:
    @pytest.mark.asyncio
    async def test_one_failed_batch_does_not_break_others(self):
        chunks = _chunks(6)
        llm = _make_llm([
            _answer([{"fact": "факт 1", "chunk_ref": "C1", "topic": "Тема 1"}]),
            RuntimeError("провайдер упал"),
            _answer([{"fact": "факт 3", "chunk_ref": "C5", "topic": "Тема 2"}]),
        ])
        result = await collect_facts(llm, chunks, batch_size=2, rng=random.Random(1))
        assert len(result.facts) == 2
        assert {f.text for f in result.facts} == {"факт 1", "факт 3"}

    @pytest.mark.asyncio
    async def test_failed_batch_is_logged(self):
        chunks = _chunks(4)
        llm = _make_llm([
            RuntimeError("провайдер упал"),
            _answer([{"fact": "факт", "chunk_ref": "C3", "topic": "Тема"}]),
        ])
        with _capture_logs() as records:
            result = await collect_facts(llm, chunks, batch_size=2, rng=random.Random(1))
        assert len(result.facts) == 1
        assert any("TestFacts" in rec for rec in records)
        assert any("не обработана" in rec for rec in records)

    @pytest.mark.asyncio
    async def test_no_facts_raises_runtime_error(self):
        chunks = _chunks(4)
        llm = _make_llm([_answer([]), _answer([])])
        with pytest.raises(RuntimeError, match="TestFacts"):
            await collect_facts(llm, chunks, batch_size=2, rng=random.Random(1))

    @pytest.mark.asyncio
    async def test_all_batches_failed_raises_runtime_error(self):
        chunks = _chunks(4)
        llm = _make_llm([RuntimeError("упал"), RuntimeError("упал")])
        with pytest.raises(RuntimeError, match="TestFacts"):
            await collect_facts(llm, chunks, batch_size=2, rng=random.Random(1))

    @pytest.mark.asyncio
    async def test_no_chunks_raises_runtime_error(self):
        llm = _make_llm([])
        with pytest.raises(RuntimeError, match="TestFacts"):
            await collect_facts(llm, [], rng=random.Random(1))


# ============================================================================
#  Reduce: покрытие тем и порядок
# ============================================================================

class TestReduce:
    @pytest.mark.asyncio
    async def test_topics_repeat_three_or_four_times(self):
        """8 тем по 30 фактов → 3–4 вопроса на тему."""
        chunks = _chunks(24)
        topics = [f"Тема {i}" for i in range(8)]
        llm = _make_llm([
            _answer(_spread_facts(topics, 6, [f"C{i + 1}" for i in range(24)])),
        ])
        result = await collect_facts(llm, chunks, batch_size=24, max_facts=30, rng=random.Random(1))
        counts: dict[str, int] = {}
        for topic in result.topics:
            counts[topic] = counts.get(topic, 0) + 1
        assert len(counts) == 8
        assert all(3 <= c <= 4 for c in counts.values())
        assert sum(counts.values()) == len(result.facts) <= 30

    @pytest.mark.asyncio
    async def test_topics_length_equals_facts_length(self):
        chunks = _chunks(12)
        topics = [f"Тема {i}" for i in range(6)]
        llm = _make_llm([_answer(_spread_facts(topics, 4, [f"C{i + 1}" for i in range(12)]))])
        result = await collect_facts(llm, chunks, batch_size=12, max_facts=30, rng=random.Random(1))
        assert len(result.topics) == len(result.facts)
        for fact, topic in zip(result.facts, result.topics):
            assert fact.topic == topic

    @pytest.mark.asyncio
    async def test_adjacent_topics_differ(self):
        """Вопросы по одной теме не стоят рядом."""
        chunks = _chunks(24)
        topics = [f"Тема {i}" for i in range(8)]
        llm = _make_llm([
            _answer(_spread_facts(topics, 6, [f"C{i + 1}" for i in range(24)])),
        ])
        result = await collect_facts(llm, chunks, batch_size=24, max_facts=30, rng=random.Random(1))
        for a, b in zip(result.topics, result.topics[1:]):
            assert a != b

    @pytest.mark.asyncio
    async def test_rare_topics_merged_into_dominant(self):
        """Темы с одним-двумя фактами поглощаются самой частой."""
        chunks = _chunks(12)
        facts = []
        for i in range(6):
            facts.append({"fact": f"частый факт {i}", "chunk_ref": f"C{i + 1}", "topic": "Главная"})
        for i in range(4):
            facts.append({"fact": f"факт темы B {i}", "chunk_ref": f"C{7 + i}", "topic": "Тема B"})
        facts.append({"fact": "редкий факт", "chunk_ref": "C11", "topic": "Одиночка"})
        facts.append({"fact": "редкий факт 2", "chunk_ref": "C12", "topic": "одиночка"})
        llm = _make_llm([_answer(facts)])
        result = await collect_facts(llm, chunks, batch_size=12, max_facts=30, rng=random.Random(1))
        # «Одиночка» и «одиночка» — одна тема после нормализации, и она
        # редкая → поглощается «Главной». «Тема B» остаётся отдельной.
        assert set(result.topics) == {"Главная", "Тема B"}
        assert "Одиночка" not in result.topics

    @pytest.mark.asyncio
    async def test_rare_topics_do_not_collapse_test_to_single_topic(self):
        """Слияние не должно оставлять в тесте единственную тему.

        Если слить всё в самую частую, тест станет «вопросами по первому
        разделу» — материал не покрыт. Поэтому одну тему оставляем.
        """
        chunks = _chunks(12)
        facts = []
        for i in range(6):
            facts.append({"fact": f"частый факт {i}", "chunk_ref": f"C{i + 1}", "topic": "Главная"})
        for i in range(4):
            facts.append({"fact": f"редкий факт {i}", "chunk_ref": f"C{7 + i}", "topic": f"Редкая {i}"})
        llm = _make_llm([_answer(facts)])
        result = await collect_facts(llm, chunks, batch_size=12, max_facts=30, rng=random.Random(1))
        assert len(set(result.topics)) >= 2
        assert "Главная" in result.topics

    @pytest.mark.asyncio
    async def test_exact_duplicate_topic_names_merged(self):
        """Регистр и пробелы не делают новую тему."""
        chunks = _chunks(4)
        facts = [
            {"fact": "факт 1", "chunk_ref": "C1", "topic": "Формулы"},
            {"fact": "факт 2", "chunk_ref": "C2", "topic": "формулы"},
            {"fact": "факт 3", "chunk_ref": "C3", "topic": "  ФОРМУЛЫ "},
        ]
        llm = _make_llm([_answer(facts)])
        result = await collect_facts(llm, chunks, batch_size=4, max_facts=30, rng=random.Random(1))
        assert len(result.facts) == 3
        assert len(set(result.topics)) == 1

    @pytest.mark.asyncio
    async def test_more_topics_than_max_facts_drops_extras(self):
        """Темам, которым досталось 0 вопросов, в тесте нет."""
        chunks = _chunks(20)
        topics = [f"Тема {i}" for i in range(40)]
        llm = _make_llm([_answer(_spread_facts(topics, 2, [f"C{i + 1}" for i in range(20)]))])
        result = await collect_facts(llm, chunks, batch_size=20, max_facts=10, rng=random.Random(1))
        assert len(result.facts) <= 10
        assert len(set(result.topics)) <= 10


# ============================================================================
#  Стохастичность и воспроизводимость
# ============================================================================

class TestRandomness:
    @pytest.mark.asyncio
    async def test_same_seed_same_result(self):
        chunks = _chunks(24)
        topics = [f"Тема {i}" for i in range(8)]
        answers = [_answer(_spread_facts(topics, 6, [f"C{i + 1}" for i in range(24)]))]

        llm1 = _make_llm(list(answers))
        first = await collect_facts(llm1, chunks, batch_size=24, max_facts=30, rng=random.Random(42))
        llm2 = _make_llm(list(answers))
        second = await collect_facts(llm2, chunks, batch_size=24, max_facts=30, rng=random.Random(42))

        assert [f.text for f in first.facts] == [f.text for f in second.facts]
        assert first.topics == second.topics

    @pytest.mark.asyncio
    async def test_different_seed_different_result(self):
        chunks = _chunks(24)
        topics = [f"Тема {i}" for i in range(8)]
        answers = [_answer(_spread_facts(topics, 6, [f"C{i + 1}" for i in range(24)]))]

        llm1 = _make_llm(list(answers))
        first = await collect_facts(llm1, chunks, batch_size=24, max_facts=30, rng=random.Random(1))
        llm2 = _make_llm(list(answers))
        second = await collect_facts(llm2, chunks, batch_size=24, max_facts=30, rng=random.Random(2))

        assert [f.text for f in first.facts] != [f.text for f in second.facts]

    @pytest.mark.asyncio
    async def test_rng_none_still_works(self):
        """Без rng результат всё равно корректен — просто случайный."""
        chunks = _chunks(24)
        topics = [f"Тема {i}" for i in range(8)]
        llm = _make_llm([
            _answer(_spread_facts(topics, 6, [f"C{i + 1}" for i in range(24)])),
        ])
        result = await collect_facts(llm, chunks, batch_size=24, max_facts=30)
        assert 0 < len(result.facts) <= 30
        assert len(result.topics) == len(result.facts)
        for a, b in zip(result.topics, result.topics[1:]):
            assert a != b
