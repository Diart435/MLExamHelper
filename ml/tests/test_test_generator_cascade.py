"""Генерация теста: единый путь «N вопросов — N блоков — N тем».

Раньше путь выбирался по объёму материала (fast / map-reduce). Теперь путь
один: сколько вопросов насчитано по объёму материала, столько блоков уходит
в модель. Проверяем ровно это:

  - размер выбирает код по объёму материала (`test_size.questions_for_pages`);
  - в контекст уходит ровно N блоков — ни больше (дорого), ни меньше;
  - блоки разбросаны по документу (окна со случайными разрывами), а не взяты
    с начала: префиксом тест был однобоким;
  - материал меньше, чем расчётный размер, — вопросов столько, сколько есть
    блоков;
  - каждый вопрос привязан к своему блоку из плана (позиционно);
  - повторный прогон по тому же материалу берёт другие окна.

Внутреннее поле `CreateTestTask.num_questions` (прямые вызовы генератора и
тесты) размер задавать может — в payload'е его нет, поэтому в проде размер
всегда считается по объёму материала.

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
from app.services.test_generator import TestGenerator, question_mix, spread_types
from app.services.test_size import questions_for_pages
from app.services.vector_store import InMemoryVectorStore


MATERIAL_ID = 101
LABELS_RE = re.compile(r"\[(C\d+)\]")
# Номер блока в тексте фикстуры: «текст блока 42 — раздел 4, тема …».
BLOCK_RE = re.compile(r"текст блока (\d+)")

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
    размер теста в legacy-ветке.
    """
    store = InMemoryVectorStore()
    rag = RAGService(store=store, embeddings=_StubEmbeddings(), llm=MagicMock())
    for i in range(count):
        await store.add(
            f"{MATERIAL_ID}:{i:06d}",
            f"текст блока {i} — раздел {i // 10}",
            np.random.rand(8).astype(np.float32),
            str(MATERIAL_ID),
            page_number=i // CHUNKS_PER_PAGE + 1,
            ordinal=i,
        )
    return rag


def _pages_of(count: int) -> int:
    """Сколько страниц в материале из `count` чанков (3 чанка на страницу)."""
    return -(-count // CHUNKS_PER_PAGE)


def _test_payload(n: int, difficulty: str) -> str:
    """Ответ генератора: N вопросов нужных типов (микс — по сложности).

    Метку блока ставим всем вопросам одну и ту же (`C1`) — так проверяется
    позиционная привязка: код обязан переписать её на блок из плана.
    """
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


class _FakeLLM:
    """Мок LLM, который различает вызовы по требуемой схеме.

    Схемы у двух вызовов разные и непересекающиеся: у планировщика — `topics`,
    у генератора — `questions`. Схемы с `facts` (старая map-фаза) больше нет:
    её появление означало бы, что генератор снова пошёл по map-reduce.
    """

    def __init__(self, test_payload: str) -> None:
        self.test_payload = test_payload
        self.planner_calls = 0
        self.generate_calls = 0
        self.calls: list[dict] = []
        self.schemas: list[dict] = []

    async def chat_json(
        self, user_message, *, validator, system_prompt=None,
        max_retries=3, schema=None, max_tokens=None,
    ):
        props = set((schema or {}).get("properties", {}))
        self.calls.append({"user": user_message, "system": system_prompt, "schema": schema})
        self.schemas.append(schema or {})
        if "topics" in props:
            self.planner_calls += 1
            # Сколько тем нужно — прямо из схемы планировщика (minItems=maxItems=N).
            n = schema["properties"]["topics"]["maxItems"]
            raw = json.dumps(
                {"topics": [f"тема {i + 1}" for i in range(n)]}, ensure_ascii=False,
            )
        else:
            self.generate_calls += 1
            raw = self.test_payload
        return validator(json.loads(raw))


def _labels_in(prompt: str) -> list[str]:
    """Метки блоков, попавших в текст промпта."""
    return LABELS_RE.findall(prompt)


def _blocks_in(prompt: str) -> list[int]:
    """Номера блоков материала, попавших в текст промпта (по тексту фикстуры)."""
    return [int(x) for x in BLOCK_RE.findall(prompt)]


def _plan_blocks(system: str) -> list[str]:
    """Метка блока из каждой строки плана («… | блок C7»)."""
    return [
        line.split("| блок ")[1].strip()
        for line in system.splitlines()
        if "| блок " in line
    ]


def _task(**kwargs) -> CreateTestTask:
    params = {
        "task_id": "t1",
        "test_id": "T1",
        "material_ids": [MATERIAL_ID],
        "title": "Quiz",
        "num_questions": None,
        "difficulty": "medium",
    }
    params.update(kwargs)
    return CreateTestTask(**params)


class TestSizeFromVolume:
    """Размер теста выбирает код по объёму материала."""

    @pytest.mark.asyncio
    async def test_size_comes_from_material_volume(self):
        """10 чанков (4 страницы) → 8 вопросов по таблице владельца."""
        rag = await _rag_with_chunks(10)
        expected_n = questions_for_pages(_pages_of(10))
        llm = _FakeLLM(_test_payload(expected_n, "medium"))
        gen = TestGenerator(rag=rag, llm=llm)

        test = await gen.generate(_task(num_questions=None))

        assert len(test.questions) == expected_n

    @pytest.mark.asyncio
    async def test_internal_num_questions_overrides_volume(self):
        """Внутреннее поле задаёт размер для прямых вызовов генератора.

        В payload'е его нет — в проде размер всегда считается по объёму.
        """
        rag = await _rag_with_chunks(10)
        llm = _FakeLLM(_test_payload(5, "medium"))
        gen = TestGenerator(rag=rag, llm=llm)

        test = await gen.generate(_task(num_questions=5))

        assert len(test.questions) == 5

    @pytest.mark.asyncio
    async def test_material_smaller_than_size(self):
        """Материала меньше расчётного размера — вопросов столько, сколько
        есть блоков: добивать нечем."""
        rag = await _rag_with_chunks(2)
        llm = _FakeLLM(_test_payload(2, "medium"))
        gen = TestGenerator(rag=rag, llm=llm)

        test = await gen.generate(_task(num_questions=None))

        assert len(test.questions) == 2


class TestContextBudget:
    """В контекст уходит ровно N блоков — ни больше, ни меньше."""

    @pytest.mark.asyncio
    async def test_prompt_holds_exactly_n_blocks(self):
        """200 чанков материала, 10 вопросов — в промпте 10 блоков, не 200."""
        rag = await _rag_with_chunks(200)
        llm = _FakeLLM(_test_payload(10, "medium"))
        gen = TestGenerator(rag=rag, llm=llm)

        await gen.generate(_task(num_questions=10))

        used = _labels_in(llm.calls[-1]["user"])
        assert len(used) == 10
        assert len(set(used)) == 10

    @pytest.mark.asyncio
    async def test_blocks_spread_over_whole_document(self):
        """Блоки разбросаны по документу, а не взяты с начала.

        Окна режут документ на пропорциональные зоны, поэтому блок есть и в
        начале, и в конце — префиксом тест был однобоким.
        """
        rag = await _rag_with_chunks(200)
        llm = _FakeLLM(_test_payload(10, "medium"))
        gen = TestGenerator(rag=rag, llm=llm, seed=7)

        await gen.generate(_task(num_questions=10))

        blocks = _blocks_in(llm.calls[-1]["user"])
        assert len(blocks) == 10
        assert min(blocks) < 40
        assert max(blocks) >= 160

    @pytest.mark.asyncio
    async def test_different_seeds_take_different_windows(self):
        """Повторный прогон по тому же материалу берёт другие куски."""
        rag = await _rag_with_chunks(200)
        llm1 = _FakeLLM(_test_payload(10, "medium"))
        llm2 = _FakeLLM(_test_payload(10, "medium"))

        await TestGenerator(rag=rag, llm=llm1, seed=1).generate(_task(num_questions=10))
        await TestGenerator(rag=rag, llm=llm2, seed=2).generate(_task(num_questions=10))

        first = set(_blocks_in(llm1.calls[-1]["user"]))
        second = set(_blocks_in(llm2.calls[-1]["user"]))
        assert first != second

    @pytest.mark.asyncio
    async def test_seed_is_logged_and_reproducible(self):
        """Сид задаётся один раз на прогон: с ним выборка повторяется."""
        rag = await _rag_with_chunks(200)
        llm1 = _FakeLLM(_test_payload(10, "medium"))
        llm2 = _FakeLLM(_test_payload(10, "medium"))

        gen1 = TestGenerator(rag=rag, llm=llm1, seed=99)
        gen2 = TestGenerator(rag=rag, llm=llm2, seed=99)

        assert gen1.seed == 99
        await gen1.generate(_task(num_questions=10))
        await gen2.generate(_task(num_questions=10))

        assert _blocks_in(llm1.calls[-1]["user"]) == _blocks_in(llm2.calls[-1]["user"])


class TestQuestionBinding:
    """Вопрос привязан к своему блоку из плана."""

    @pytest.mark.asyncio
    async def test_question_bound_to_planned_block(self):
        """Метка блока у вопроса = метка на его строке плана.

        Модель в моке отвечает «C1» на все вопросы — код обязан переписать
        метку на блок из плана (позиционная привязка).
        """
        rag = await _rag_with_chunks(200)
        llm = _FakeLLM(_test_payload(10, "medium"))
        gen = TestGenerator(rag=rag, llm=llm, seed=3)

        test = await gen.generate(_task(num_questions=10))

        planned = _plan_blocks(llm.calls[-1]["system"])
        assert len(planned) == 10
        assert [q.source_chunk_ref for q in test.questions] == planned

    @pytest.mark.asyncio
    async def test_source_chunk_id_resolves(self):
        """Метка разворачивается в UUID чанка — у каждого вопроса свой."""
        rag = await _rag_with_chunks(200)
        llm = _FakeLLM(_test_payload(10, "medium"))
        gen = TestGenerator(rag=rag, llm=llm, seed=3)

        test = await gen.generate(_task(num_questions=10))

        ids = [q.source_chunk_id for q in test.questions]
        assert all(ids)
        assert len(set(ids)) == 10

    @pytest.mark.asyncio
    async def test_plan_line_carries_topic_and_block(self):
        """В строке плана — и тема, и метка блока-источника."""
        rag = await _rag_with_chunks(20)
        llm = _FakeLLM(_test_payload(5, "medium"))
        gen = TestGenerator(rag=rag, llm=llm, seed=3)

        await gen.generate(_task(num_questions=5))

        system = llm.calls[-1]["system"]
        lines = [ln for ln in system.splitlines() if "| блок " in ln]
        assert len(lines) == 5
        assert all("тема: «" in ln for ln in lines)


class TestCalls:
    """Два вызова LLM на тест: планировщик и генератор."""

    @pytest.mark.asyncio
    async def test_planner_and_generator_called_once(self):
        rag = await _rag_with_chunks(50)
        llm = _FakeLLM(_test_payload(7, "medium"))
        gen = TestGenerator(rag=rag, llm=llm, seed=5)

        await gen.generate(_task(num_questions=7))

        assert llm.planner_calls == 1
        assert llm.generate_calls == 1
        assert len(llm.calls) == 2

    @pytest.mark.asyncio
    async def test_no_map_reduce_phase(self):
        """Старая map-фаза (схема с `facts`) больше не вызывается."""
        rag = await _rag_with_chunks(200)
        llm = _FakeLLM(_test_payload(10, "medium"))
        gen = TestGenerator(rag=rag, llm=llm, seed=5)

        await gen.generate(_task(num_questions=10))

        for schema in llm.schemas:
            assert "facts" not in schema.get("properties", {})
