"""Гибрид генерации: маленький материал целиком, большой — через map-reduce.

Проверяем ровно то, ради чего гибрид и делался:

  - маленький материал идёт по старому пути (планировщик + весь текст);
  - большой материал НЕ идёт по старому пути: «первые N чанков» покрывали
    меньше трети лекции, поэтому вместо них собираются факты по всему
    документу;
  - вопросы покрывают документ целиком, а не его начало;
  - каждый вопрос привязан к блоку, из которого взят его факт;
  - темы чередуются: вопросы по одной теме не стоят подряд.

Размер теста на обоих путях считает КОД по объёму материала
(`test_size.py`): число страниц → число вопросов. Поэтому фикстуры
задают чанкам реальные номера страниц (примерно три чанка на страницу) —
иначе объём материала не считается и размер не выводится.

Без реального провайдера LLM — мокаем LLMClient.
"""

from __future__ import annotations

import json
import re
from unittest.mock import MagicMock

import numpy as np
import pytest

from app.contracts import CreateTestTask
from app.services.rag import RAGService
from app.services.test_generator import (
    MAX_CONTEXT_CHUNKS,
    TestGenerator,
    question_mix,
    spread_types,
)
from app.services.test_size import questions_for_pages
from app.services.vector_store import InMemoryVectorStore, normalize_chunk_id


MATERIAL_ID = 101
TOPICS = ["тема A", "тема B", "тема C"]
LABELS_RE = re.compile(r"\[(C\d+)\]")
# В map-промпте метки идут списком без скобок: «Метки блоков: C1, C2, …».
BARE_LABELS_RE = re.compile(r"C\d+")

# Сколько чанков на страницу в фикстурах: примерно столько, сколько даёт
# нарезка PDF средней плотности. Номера страниц нужны для расчёта объёма.
CHUNKS_PER_PAGE = 3


class _StubEmbeddings:
    async def embed(self, text: str) -> list[float]:
        return [0.0] * 8

    async def embed_batch(self, texts: list[str]) -> list[list[float]]:
        return [[0.0] * 8 for _ in texts]


async def _rag_with_chunks(count: int) -> RAGService:
    """RAGService с `count` чанками материала — в порядке документа.

    Порядок важен: по нему считаются метки C1… и по нему же видно, покрывает
    ли тест документ целиком.

    У каждого чанка проставлен номер страницы (примерно `CHUNKS_PER_PAGE`
    чанков на страницу) — по нему код считает объём материала, а по объёму —
    размер теста.
    """
    store = InMemoryVectorStore()
    rag = RAGService(store=store, embeddings=_StubEmbeddings(), llm=MagicMock())
    for i in range(count):
        await store.add(
            f"{MATERIAL_ID}:{i:06d}",
            f"текст блока {i} — раздел {i // 10}, тема {TOPICS[i % len(TOPICS)]}",
            np.random.rand(8).astype(np.float32),
            str(MATERIAL_ID),
            page_number=i // CHUNKS_PER_PAGE + 1,
            ordinal=i,
        )
    return rag


def _pages_of(count: int) -> int:
    """Сколько страниц в материале из `count` чанков (3 чанка на страницу)."""
    return -(-count // CHUNKS_PER_PAGE)


def _map_payload(user_message: str) -> str:
    """Ответ map-фазы: по одному факту на каждую тему, из первых блоков пачки.

    Метки блоков пачки берём из самого промпта — так тест работает с любым
    разбиением на пачки и не подгоняет ответ под заранее известные номера.
    """
    labels = BARE_LABELS_RE.findall(user_message.split("Метки блоков:")[-1])
    facts = [
        {
            "fact": f"факт {i} из блока {label}",
            "chunk_ref": label,
            "topic": TOPICS[i % len(TOPICS)],
        }
        for i, label in enumerate(labels[: len(TOPICS)])
    ]
    return json.dumps({"facts": facts}, ensure_ascii=False)


def _test_payload(n: int, difficulty: str) -> str:
    """Ответ генератора: N вопросов нужных типов (микс — по сложности)."""
    types = spread_types(question_mix(n, difficulty))
    questions: list[dict] = []
    for i, qtype in enumerate(types, start=1):
        common = {
            "id": i,
            "type_question": qtype,
            "text": f"Вопрос {i}?",
            "key_points": [],
            "source_chunk_ref": "C1",
        }
        if qtype == "single_choice":
            common["options"] = ["A", "B", "C", "D"]
            common["answer_key"] = {"correct_index": 0, "explanation": "потому что A"}
        elif qtype == "multi_choice":
            common["options"] = ["A", "B", "C", "D", "E"]
            common["answer_key"] = {"correct_indexes": [0, 2], "explanation": "A и C"}
        else:
            common["options"] = []
            common["answer_key"] = {
                "reference_answer": "Эталонный ответ",
                "explanation": "пояснение",
            }
            common["key_points"] = ["пункт 1"]
        questions.append(common)
    return json.dumps({"title": "Тест по лекции", "questions": questions}, ensure_ascii=False)


def _planner_payload(num_questions: int) -> str:
    """Ответ планировщика: темы с количеством вопросов на каждую."""
    half = num_questions // 2
    return json.dumps(
        {
            "topics": [
                {"topic": "тема A", "count": half},
                {"topic": "тема B", "count": num_questions - half},
            ],
        },
        ensure_ascii=False,
    )


class _FakeLLM:
    """Мок LLM, который различает вызовы по требуемой схеме.

    Схемы у трёх вызовов разные и непересекающиеся: у map-фазы в свойствах
    `facts`, у планировщика — `topics`, у генератора — `questions`. Раньше
    планировщик отличался полем `num_questions`, но поля больше нет: размер
    считает код, и в схеме ответа модели остались одни `topics`.
    """

    def __init__(self, test_payload: str, planner_payload: str | None = None) -> None:
        self.test_payload = test_payload
        self.planner_payload = planner_payload
        self.map_calls = 0
        self.planner_calls = 0
        self.generate_calls = 0
        self.calls: list[dict] = []

    async def chat_json(
        self, user_message, *, validator, system_prompt=None,
        max_retries=3, schema=None, max_tokens=None,
    ):
        props = set((schema or {}).get("properties", {}))
        self.calls.append({"user": user_message, "system": system_prompt, "schema": schema})
        if "facts" in props:
            self.map_calls += 1
            raw = _map_payload(user_message)
        elif "topics" in props:
            self.planner_calls += 1
            raw = self.planner_payload or _planner_payload(6)
        else:
            self.generate_calls += 1
            raw = self.test_payload
        return validator(json.loads(raw))


def _labels_in(prompt: str) -> list[str]:
    """Метки блоков, попавших в текст промпта."""
    return LABELS_RE.findall(prompt)


class TestFastPath:
    """Маленький материал: всё как раньше — планировщик + материал целиком."""

    @pytest.mark.asyncio
    async def test_small_material_uses_planner_and_whole_text(self):
        rag = await _rag_with_chunks(10)
        # 10 чанков по 3 на страницу → 4 страницы → 8 вопросов по объёму.
        expected_n = questions_for_pages(_pages_of(10))
        llm = _FakeLLM(_test_payload(expected_n, "medium"), _planner_payload(expected_n))
        gen = TestGenerator(rag=rag, llm=llm)

        task = CreateTestTask(
            task_id="t1", test_id="T1", material_ids=[MATERIAL_ID],
            title="Quiz", num_questions=None, difficulty="medium",
        )
        test = await gen.generate(task)

        assert llm.planner_calls == 1
        assert llm.map_calls == 0
        assert len(test.questions) == expected_n
        # Весь материал — в промпте: 10 блоков, все с метками.
        used = _labels_in(llm.calls[-1]["user"])
        assert len(used) == 10

    @pytest.mark.asyncio
    async def test_fast_path_size_comes_from_material_volume(self):
        """Размер fast-пути считает код по страницам материала."""
        rag = await _rag_with_chunks(10)
        expected_n = questions_for_pages(_pages_of(10))
        llm = _FakeLLM(_test_payload(expected_n, "medium"), _planner_payload(expected_n))
        gen = TestGenerator(rag=rag, llm=llm)

        task = CreateTestTask(
            task_id="t1", test_id="T1", material_ids=[MATERIAL_ID],
            title="Quiz", num_questions=None, difficulty="medium",
        )
        test = await gen.generate(task)
        assert len(test.questions) == expected_n

    @pytest.mark.asyncio
    async def test_fast_path_binds_questions_to_chunks(self):
        rag = await _rag_with_chunks(10)
        expected_n = questions_for_pages(_pages_of(10))
        llm = _FakeLLM(_test_payload(expected_n, "medium"), _planner_payload(expected_n))
        gen = TestGenerator(rag=rag, llm=llm)

        task = CreateTestTask(
            task_id="t1", test_id="T1", material_ids=[MATERIAL_ID],
            title="Quiz", num_questions=None, difficulty="medium",
        )
        test = await gen.generate(task)
        assert all(q.source_chunk_id for q in test.questions)


class TestMapReducePath:
    """Большой материал: факты по всему документу, потом тест по ним."""

    @pytest.mark.asyncio
    async def test_big_material_skips_planner(self):
        rag = await _rag_with_chunks(MAX_CONTEXT_CHUNKS + 30)
        llm = _FakeLLM(_test_payload(21, "medium"))
        gen = TestGenerator(rag=rag, llm=llm)

        task = CreateTestTask(
            task_id="t1", test_id="T1", material_ids=[MATERIAL_ID],
            title="Quiz", num_questions=None, difficulty="medium",
        )
        await gen.generate(task)

        # Планировщик на этом пути не зовём: он смотрел бы на обрезанный
        # контекст и не увидел бы материал целиком.
        assert llm.planner_calls == 0
        assert llm.map_calls == 7  # 150 блоков по 24 в пачке
        assert llm.generate_calls == 1

    @pytest.mark.asyncio
    async def test_size_comes_from_facts(self):
        """Размер теста — число собранных фактов (21 = 7 пачек × 3 темы).

        По объёму материала код посчитал бы 30 вопросов (50 страниц), но
        фактов собралось 21 — и добивать их нечем.
        """
        rag = await _rag_with_chunks(MAX_CONTEXT_CHUNKS + 30)
        llm = _FakeLLM(_test_payload(21, "medium"))
        gen = TestGenerator(rag=rag, llm=llm)

        task = CreateTestTask(
            task_id="t1", test_id="T1", material_ids=[MATERIAL_ID],
            title="Quiz", num_questions=None, difficulty="medium",
        )
        test = await gen.generate(task)
        assert len(test.questions) == 21

    @pytest.mark.asyncio
    async def test_size_is_capped_by_material_volume(self):
        """Размер map-пути = min(правило по объёму, число фактов).

        150 чанков = 50 страниц → правило даёт 30 вопросов, фактов собрано
        21 → тест из 21 вопроса.
        """
        rag = await _rag_with_chunks(MAX_CONTEXT_CHUNKS + 30)
        rule_n = questions_for_pages(_pages_of(MAX_CONTEXT_CHUNKS + 30))
        llm = _FakeLLM(_test_payload(21, "medium"))
        gen = TestGenerator(rag=rag, llm=llm)

        task = CreateTestTask(
            task_id="t1", test_id="T1", material_ids=[MATERIAL_ID],
            title="Quiz", num_questions=None, difficulty="medium",
        )
        test = await gen.generate(task)
        assert len(test.questions) == min(rule_n, 21)

    @pytest.mark.asyncio
    async def test_context_holds_only_blocks_behind_facts(self):
        """В промпт попадают только блоки-источники фактов — и все они."""
        rag = await _rag_with_chunks(MAX_CONTEXT_CHUNKS + 30)
        llm = _FakeLLM(_test_payload(21, "medium"))
        gen = TestGenerator(rag=rag, llm=llm)

        task = CreateTestTask(
            task_id="t1", test_id="T1", material_ids=[MATERIAL_ID],
            title="Quiz", num_questions=None, difficulty="medium",
        )
        await gen.generate(task)

        used = _labels_in(llm.calls[-1]["user"])
        # 21 факт из 21 разных блоков — в промпте ровно 21 блок, а не 150.
        assert len(used) == 21
        assert len(set(used)) == 21

    @pytest.mark.asyncio
    async def test_test_covers_whole_document(self):
        """Блоки-источники разбросаны по документу, а не взяты с начала."""
        rag = await _rag_with_chunks(MAX_CONTEXT_CHUNKS + 30)
        llm = _FakeLLM(_test_payload(21, "medium"))
        gen = TestGenerator(rag=rag, llm=llm)

        task = CreateTestTask(
            task_id="t1", test_id="T1", material_ids=[MATERIAL_ID],
            title="Quiz", num_questions=None, difficulty="medium",
        )
        await gen.generate(task)

        used = sorted(int(label[1:]) for label in _labels_in(llm.calls[-1]["user"]))
        # Последняя пачка (блоки 125..150) обязана попасть в тест — иначе
        # вторая половина лекции в тест не попадает, как и раньше.
        assert max(used) > 120
        # И блоки из начала документа тоже — тест не «хвост».
        assert min(used) <= 25

    @pytest.mark.asyncio
    async def test_questions_bound_to_their_fact_chunk(self):
        """Вопрос ссылается на блок, из которого взят его факт."""
        rag = await _rag_with_chunks(MAX_CONTEXT_CHUNKS + 30)
        llm = _FakeLLM(_test_payload(21, "medium"))
        gen = TestGenerator(rag=rag, llm=llm)

        task = CreateTestTask(
            task_id="t1", test_id="T1", material_ids=[MATERIAL_ID],
            title="Quiz", num_questions=None, difficulty="medium",
        )
        test = await gen.generate(task)

        expected = {
            normalize_chunk_id(f"{MATERIAL_ID}:{int(label[1:]) - 1:06d}")
            for label in _labels_in(llm.calls[-1]["user"])
        }
        got = {q.source_chunk_id for q in test.questions}
        assert got <= expected
        assert len(got) == 21

    @pytest.mark.asyncio
    async def test_prompt_carries_facts_and_topics(self):
        """В промпте видно и тему, и опорный факт с меткой блока."""
        rag = await _rag_with_chunks(MAX_CONTEXT_CHUNKS + 30)
        llm = _FakeLLM(_test_payload(21, "medium"))
        gen = TestGenerator(rag=rag, llm=llm)

        task = CreateTestTask(
            task_id="t1", test_id="T1", material_ids=[MATERIAL_ID],
            title="Quiz", num_questions=None, difficulty="medium",
        )
        await gen.generate(task)

        system = llm.calls[-1]["system"]
        assert "факт:" in system
        assert "тема: «тема A»" in system
        plan_lines = [ln for ln in system.splitlines() if "факт:" in ln]
        assert len(plan_lines) == 21

    @pytest.mark.asyncio
    async def test_topics_have_no_adjacent_duplicates(self):
        """Темы из фактов уже перемешаны: соседние вопросы — разные темы."""
        rag = await _rag_with_chunks(MAX_CONTEXT_CHUNKS + 30)
        llm = _FakeLLM(_test_payload(21, "medium"))
        gen = TestGenerator(rag=rag, llm=llm)

        task = CreateTestTask(
            task_id="t1", test_id="T1", material_ids=[MATERIAL_ID],
            title="Quiz", num_questions=None, difficulty="medium",
        )
        await gen.generate(task)

        system = llm.calls[-1]["system"]
        lines = [ln for ln in system.splitlines() if "факт:" in ln]
        topics = [ln.split("«")[1].split("»")[0] for ln in lines]
        assert len(topics) == 21
        assert all(a != b for a, b in zip(topics, topics[1:]))

    @pytest.mark.asyncio
    async def test_no_facts_raises_value_error(self):
        """Ни одного факта — обычная ошибка, а не пустой тест."""
        rag = await _rag_with_chunks(MAX_CONTEXT_CHUNKS + 30)

        class _EmptyLLM(_FakeLLM):
            async def chat_json(self, user_message, *, validator, system_prompt=None,
                                max_retries=3, schema=None, max_tokens=None):
                props = set((schema or {}).get("properties", {}))
                if "facts" in props:
                    self.map_calls += 1
                    return validator({"facts": []})
                raise AssertionError("генератор не должен был зваться")

        llm = _EmptyLLM(_test_payload(21, "medium"))
        gen = TestGenerator(rag=rag, llm=llm)

        task = CreateTestTask(
            task_id="t1", test_id="T1", material_ids=[MATERIAL_ID],
            title="Quiz", num_questions=None, difficulty="medium",
        )
        with pytest.raises(ValueError, match="facts"):
            await gen.generate(task)
