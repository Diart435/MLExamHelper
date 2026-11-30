"""Тесты для генерации тестов: TestGenerator, process_create_test, LLMClient.chat_json.

Без реального провайдера LLM — мокаем LLMClient. Цель — убедиться, что:
  - TestGenerator правильно собирает контекст и парсит ответ LLM
  - микс типов вопросов соответствует сложности (70/30/0, 40/30/30, 10/30/60)
  - количество вопросов укладывается в лимиты заказчика (1..30), а если не
    задано — его считает КОД по объёму материала (страницы → вопросы)
  - микс может деградировать ВНИЗ по лестнице open_answer → multi_choice →
    single_choice (такой тест принимается), но не может вырасти вверх
  - process_create_test правильно валидирует вход и формирует result
  - chat_json retry'ит на битом JSON и валидирует через переданный callable
  - _extract_json_block корректно достаёт JSON из типичных LLM-обёрток
"""

from __future__ import annotations

import json
import math
import random
import uuid
from unittest.mock import MagicMock

import numpy as np
import pytest
from loguru import logger

from app.contracts import (
    MAX_QUESTIONS,
    MIN_QUESTIONS,
    CreateTestResult,
    CreateTestTask,
    Test,
    TestQuestion,
    parse_task,
)
from app.handlers.rag import process_create_test
from app.services.llm import LLMClient, _extract_json_block
from app.services.rag import RAGService
from app.services.test_generator import (
    MAX_OPTIONS,
    MIX_SHARES,
    QUESTION_TYPE_ORDER,
    TestGenerator,
    _DIFFICULTY_TEXT,
    _question_schema,
    _system_prompt,
    question_mix,
    spread_types,
)
from app.services.test_size import questions_for_pages
from app.services.vector_store import InMemoryVectorStore, normalize_chunk_id


# Сколько чанков на страницу в фикстурах: примерно столько, сколько даёт
# нарезка PDF средней плотности. Номера страниц нужны, чтобы код мог посчитать
# объём материала, а по объёму — размер теста.
CHUNKS_PER_PAGE = 3


def _capture_logs(level: str = "INFO"):
    """Контекстный менеджер, собирающий записи loguru.

    `caplog` из pytest ловит только stdlib `logging`, а модуль пишет через
    loguru — поэтому подключаем свой sink и снимаем его по выходе.
    """
    from contextlib import contextmanager

    @contextmanager
    def _ctx():
        records: list[str] = []
        sink_id = logger.add(records.append, level=level)
        try:
            yield records
        finally:
            logger.remove(sink_id)

    return _ctx()


# ============================================================================
# _extract_json_block
# ============================================================================

class TestExtractJsonBlock:
    def test_plain_json(self):
        assert _extract_json_block('{"a": 1}') == '{"a": 1}'

    def test_json_with_preamble(self):
        s = "Вот ваш тест:\n\n{\"a\": 1}"
        assert _extract_json_block(s) == '{"a": 1}'

    def test_json_with_epilogue(self):
        s = "{\"a\": 1}\n\nГотово!"
        assert _extract_json_block(s) == '{"a": 1}'

    def test_json_in_code_fence(self):
        s = '```json\n{"a": 1, "b": [1,2]}\n```'
        assert _extract_json_block(s) == '{"a": 1, "b": [1,2]}'

    def test_json_in_code_fence_no_lang(self):
        s = '```\n{"a": 1}\n```'
        assert _extract_json_block(s) == '{"a": 1}'

    def test_no_json_passes_through(self):
        # Если JSON нет вообще — возвращаем as is, json.loads упадёт потом
        assert _extract_json_block("plain text") == "plain text"


# ============================================================================
# Микс типов вопросов и лимиты
# ============================================================================

# Таблица из спеки §5.2: (single_choice / multi_choice / open_answer).
MIX_TABLE: dict[str, dict[int, tuple[int, int, int]]] = {
    "easy": {
        1: (1, 0, 0), 2: (1, 1, 0), 3: (2, 1, 0),
        5: (3, 2, 0), 10: (7, 3, 0), 30: (21, 9, 0),
    },
    "medium": {
        1: (1, 0, 0), 2: (1, 0, 1), 3: (1, 1, 1),
        5: (2, 1, 2), 10: (4, 3, 3), 30: (12, 9, 9),
    },
    "hard": {
        1: (0, 0, 1), 2: (0, 1, 1), 3: (0, 1, 2),
        5: (0, 2, 3), 10: (1, 3, 6), 30: (3, 9, 18),
    },
}


class TestQuestionMix:
    @pytest.mark.parametrize("difficulty", sorted(MIX_TABLE))
    @pytest.mark.parametrize("n", [1, 2, 3, 5, 10, 30])
    def test_mix_matches_spec_table(self, n, difficulty):
        single, multi, open_ = MIX_TABLE[difficulty][n]
        assert question_mix(n, difficulty) == {
            "single_choice": single,
            "multi_choice": multi,
            "open_answer": open_,
        }

    @pytest.mark.parametrize("difficulty", sorted(MIX_SHARES))
    @pytest.mark.parametrize("n", [1, 2, 3, 4, 5, 7, 11, 17, 23, 30])
    def test_mix_always_sums_to_n(self, n, difficulty):
        counts = question_mix(n, difficulty)
        assert sum(counts.values()) == n
        assert all(v >= 0 for v in counts.values())

    @pytest.mark.parametrize("difficulty", sorted(MIX_SHARES))
    @pytest.mark.parametrize("n", [1, 2, 3, 4, 5, 7, 11, 17, 23, 30])
    def test_dominant_type_always_present(self, n, difficulty):
        """Тип с наибольшей долей есть в тесте всегда — даже при N=1."""
        counts = question_mix(n, difficulty)
        dominant = max(QUESTION_TYPE_ORDER, key=lambda t: MIX_SHARES[difficulty][t])
        assert counts[dominant] >= 1

    def test_easy_has_no_open_questions(self):
        assert question_mix(20, "easy") == {
            "single_choice": 14, "multi_choice": 6, "open_answer": 0,
        }

    def test_medium_mix(self):
        assert question_mix(10, "medium") == {
            "single_choice": 4, "multi_choice": 3, "open_answer": 3,
        }

    def test_hard_mix(self):
        assert question_mix(10, "hard") == {
            "single_choice": 1, "multi_choice": 3, "open_answer": 6,
        }

    def test_unknown_difficulty_raises(self):
        with pytest.raises(ValueError, match="unknown difficulty"):
            question_mix(10, "impossible")

    def test_zero_questions_raises(self):
        with pytest.raises(ValueError, match="num_questions"):
            question_mix(0, "easy")


class TestSpreadTypes:
    def test_matches_spec_example_for_hard(self):
        """Эталон из спеки §5.3 — 1 single, 3 multi, 6 open."""
        counts = question_mix(10, "hard")
        assert spread_types(counts) == [
            "open_answer", "multi_choice", "open_answer", "open_answer",
            "multi_choice", "open_answer", "open_answer", "single_choice",
            "multi_choice", "open_answer",
        ]

    @pytest.mark.parametrize("difficulty", sorted(MIX_SHARES))
    @pytest.mark.parametrize("n", [1, 2, 3, 5, 10, 30])
    def test_length_and_counts_match_mix(self, n, difficulty):
        counts = question_mix(n, difficulty)
        order = spread_types(counts)
        assert len(order) == n
        for t in QUESTION_TYPE_ORDER:
            assert order.count(t) == counts[t]

    @pytest.mark.parametrize("difficulty", sorted(MIX_SHARES))
    @pytest.mark.parametrize("n", [2, 3, 5, 10, 30])
    def test_types_are_not_one_block(self, n, difficulty):
        """Типы не идут блоком: ни одна серия подряд не длиннее потолка Д'Хондта."""
        counts = question_mix(n, difficulty)
        order = spread_types(counts)
        for t in QUESTION_TYPE_ORDER:
            share = MIX_SHARES[difficulty][t]
            if share == 0:
                continue
            limit = max(1, -(-n * share // 1))  # ceil(n * share)
            longest = 0
            run = 0
            for item in order:
                run = run + 1 if item == t else 0
                longest = max(longest, run)
            assert longest <= limit, f"{t}: серия {longest} длиннее потолка {limit}"

    def test_spread_is_deterministic(self):
        counts = question_mix(10, "medium")
        assert spread_types(counts) == spread_types(counts)


# ============================================================================
# JSON Schema ответа LLM
# ============================================================================

# Метки блоков, которые попали в контекст генерации.
CHUNK_REFS = ["C1", "C2", "C3"]


class TestQuestionSchema:
    def test_question_count_is_fixed(self):
        schema = _question_schema(10, {"single_choice": 4, "multi_choice": 3, "open_answer": 3}, CHUNK_REFS)
        questions = schema["properties"]["questions"]
        assert questions["minItems"] == 10
        assert questions["maxItems"] == 10

    def test_single_type_has_no_anyof(self):
        """Один тип в тесте — одна ветка схемы, other-типы невозможны структурно."""
        schema = _question_schema(1, {"single_choice": 1, "multi_choice": 0, "open_answer": 0}, CHUNK_REFS)
        item = schema["properties"]["questions"]["items"]
        assert "anyOf" not in item
        assert item["properties"]["type_question"]["enum"] == ["single_choice"]

    def test_all_three_branches_present(self):
        schema = _question_schema(10, {"single_choice": 1, "multi_choice": 3, "open_answer": 6}, CHUNK_REFS)
        branches = schema["properties"]["questions"]["items"]["anyOf"]
        assert len(branches) == 3
        by_type = {b["properties"]["type_question"]["enum"][0]: b for b in branches}
        assert set(by_type) == {"single_choice", "multi_choice", "open_answer"}

    def test_single_choice_requires_correct_index(self):
        schema = _question_schema(10, {"single_choice": 1, "multi_choice": 3, "open_answer": 6}, CHUNK_REFS)
        branches = schema["properties"]["questions"]["items"]["anyOf"]
        by_type = {b["properties"]["type_question"]["enum"][0]: b for b in branches}
        assert "correct_index" in by_type["single_choice"]["properties"]["answer_key"]["required"]

    def test_multi_choice_requires_correct_indexes(self):
        schema = _question_schema(10, {"single_choice": 1, "multi_choice": 3, "open_answer": 6}, CHUNK_REFS)
        branches = schema["properties"]["questions"]["items"]["anyOf"]
        by_type = {b["properties"]["type_question"]["enum"][0]: b for b in branches}
        multi = by_type["multi_choice"]
        assert "correct_indexes" in multi["properties"]["answer_key"]["required"]
        indexes = multi["properties"]["answer_key"]["properties"]["correct_indexes"]
        assert indexes["minItems"] == 2
        assert indexes["maxItems"] == 3

    def test_multi_choice_has_more_options_than_single(self):
        schema = _question_schema(10, {"single_choice": 1, "multi_choice": 3, "open_answer": 6}, CHUNK_REFS)
        branches = schema["properties"]["questions"]["items"]["anyOf"]
        by_type = {b["properties"]["type_question"]["enum"][0]: b for b in branches}
        assert by_type["multi_choice"]["properties"]["options"]["minItems"] == 4
        assert by_type["single_choice"]["properties"]["options"]["maxItems"] == 4

    def test_open_answer_requires_reference_and_criteria(self):
        schema = _question_schema(10, {"single_choice": 1, "multi_choice": 3, "open_answer": 6}, CHUNK_REFS)
        branches = schema["properties"]["questions"]["items"]["anyOf"]
        by_type = {b["properties"]["type_question"]["enum"][0]: b for b in branches}
        open_ = by_type["open_answer"]
        assert "reference_answer" in open_["properties"]["answer_key"]["required"]
        # key_points — массив критериев: 2-4 штуки.
        assert open_["properties"]["key_points"]["minItems"] == 2
        assert open_["properties"]["key_points"]["maxItems"] == 4

    def test_closed_types_have_empty_key_points(self):
        """У single_choice/multi_choice опорных пунктов нет — key_points пустой."""
        schema = _question_schema(10, {"single_choice": 1, "multi_choice": 3, "open_answer": 6}, CHUNK_REFS)
        branches = schema["properties"]["questions"]["items"]["anyOf"]
        by_type = {b["properties"]["type_question"]["enum"][0]: b for b in branches}
        for t in ("single_choice", "multi_choice"):
            assert by_type[t]["properties"]["key_points"]["maxItems"] == 0

    def test_explanation_required_for_every_type(self):
        schema = _question_schema(10, {"single_choice": 1, "multi_choice": 3, "open_answer": 6}, CHUNK_REFS)
        branches = schema["properties"]["questions"]["items"]["anyOf"]
        for b in branches:
            assert "explanation" in b["properties"]["answer_key"]["required"]

    def test_source_chunk_ref_limited_to_real_labels(self):
        """Модель может сослаться только на реально попавший в контекст блок."""
        schema = _question_schema(10, {"single_choice": 1, "multi_choice": 3, "open_answer": 6}, CHUNK_REFS)
        branches = schema["properties"]["questions"]["items"]["anyOf"]
        for b in branches:
            ref = b["properties"]["source_chunk_ref"]
            assert ref["enum"] == list(CHUNK_REFS)
            assert "source_chunk_ref" in b["required"]

    def test_source_chunk_ref_cannot_be_null(self):
        """null в enum'е — лазейка: модель писала null во все вопросы подряд,
        и привязка к источнику терялась целиком."""
        schema = _question_schema(10, {"single_choice": 1, "multi_choice": 3, "open_answer": 6}, CHUNK_REFS)
        branches = schema["properties"]["questions"]["items"]["anyOf"]
        for b in branches:
            ref = b["properties"]["source_chunk_ref"]
            assert None not in ref["enum"]
            assert ref["type"] == "string"

    def test_open_answer_options_must_be_empty(self):
        schema = _question_schema(10, {"single_choice": 1, "multi_choice": 3, "open_answer": 6}, CHUNK_REFS)
        branches = schema["properties"]["questions"]["items"]["anyOf"]
        by_type = {b["properties"]["type_question"]["enum"][0]: b for b in branches}
        assert by_type["open_answer"]["properties"]["options"]["maxItems"] == 0


class TestSystemPrompt:
    def test_prompt_lists_plan_for_every_question(self):
        counts = question_mix(10, "hard")
        types = spread_types(counts)
        prompt = _system_prompt(10, "hard", types, None)
        for i, qtype in enumerate(types, start=1):
            assert f"{i}. [{qtype}]" in prompt

    def test_prompt_contains_topics_when_plan_given(self):
        counts = question_mix(3, "medium")
        types = spread_types(counts)
        topics = ["тема раз", "тема два", "тема три"]
        prompt = _system_prompt(3, "medium", types, topics)
        for topic in topics:
            assert topic in prompt

    def test_prompt_explains_each_type(self):
        prompt = _system_prompt(10, "medium", spread_types(question_mix(10, "medium")), None)
        assert "correct_index" in prompt
        assert "correct_indexes" in prompt
        assert "reference_answer" in prompt

    def test_prompt_has_no_contradiction_about_key_points(self):
        # Раньше правило 2 требовало key_points.criteria, а правило 3 описывало
        # key_points как {points, explanation} — модель разрешала противоречие
        # двумя объектами key_points в одном вопросе. Сейчас key_points — один
        # массив строк, а объяснение живёт в answer_key.
        prompt = _system_prompt(10, "hard", spread_types(question_mix(10, "hard")), None)
        assert "key_points.criteria" not in prompt
        assert "answer_key.explanation" in prompt
        assert prompt.count("key_points —") == 1

    def test_prompt_explains_source_chunk_ref(self):
        prompt = _system_prompt(10, "hard", spread_types(question_mix(10, "hard")), None)
        assert "source_chunk_ref" in prompt


class TestCreateTestTaskLimits:
    def test_min_questions_ok(self):
        task = CreateTestTask(
            task_id="t", test_id="T", material_ids=["1"], title="X",
            num_questions=MIN_QUESTIONS,
        )
        assert task.num_questions == MIN_QUESTIONS

    def test_max_questions_ok(self):
        task = CreateTestTask(
            task_id="t", test_id="T", material_ids=["1"], title="X",
            num_questions=MAX_QUESTIONS,
        )
        assert task.num_questions == MAX_QUESTIONS

    def test_none_means_ml_decides(self):
        task = CreateTestTask(
            task_id="t", test_id="T", material_ids=["1"], title="X",
            num_questions=None,
        )
        assert task.num_questions is None

    @pytest.mark.parametrize("n", [0, -1, 31, 100])
    def test_out_of_range_raises(self, n):
        with pytest.raises(ValueError, match="num_questions"):
            CreateTestTask(
                task_id="t", test_id="T", material_ids=["1"], title="X",
                num_questions=n,
            )

    def test_invalid_difficulty_raises(self):
        with pytest.raises(ValueError, match="difficulty"):
            CreateTestTask(
                task_id="t", test_id="T", material_ids=["1"], title="X",
                num_questions=10, difficulty="impossible",
            )


# ============================================================================
# TestGenerator — с мок-LLM
# ============================================================================

def llm_response(
    single: int, multi: int = 0, open_: int = 0, chunk_ref: str = "C1",
    multi_options: int = 5,
) -> str:
    """Валидный ответ LLM с нужным количеством вопросов каждого типа.

    `multi_options` — сколько вариантов у multi_choice: по умолчанию 5
    (потолок `MAX_OPTIONS`), но тест лимита вариантов подставляет 6.
    """
    questions: list[dict] = []
    qid = 1
    for _ in range(single):
        questions.append({
            "id": qid, "type_question": "single_choice",
            "options": ["A", "B", "C", "D"], "text": f"Вопрос {qid}?",
            "answer_key": {"correct_index": 0, "explanation": "потому что A"},
            "key_points": [],
            "source_chunk_ref": chunk_ref,
        })
        qid += 1
    for _ in range(multi):
        questions.append({
            "id": qid, "type_question": "multi_choice",
            "options": [chr(ord("A") + i) for i in range(multi_options)],
            "text": f"Вопрос {qid}?",
            "answer_key": {"correct_indexes": [0, 2], "explanation": "потому что A и C"},
            "key_points": [],
            "source_chunk_ref": chunk_ref,
        })
        qid += 1
    for _ in range(open_):
        questions.append({
            "id": qid, "type_question": "open_answer", "options": [],
            "text": f"Открытый вопрос {qid}?",
            "answer_key": {
                "reference_answer": "Эталонный ответ",
                "explanation": "пояснение",
            },
            "key_points": ["пункт 1", "пункт 2"],
            "source_chunk_ref": chunk_ref,
        })
        qid += 1
    return json.dumps({"title": "Тест по лекции", "questions": questions}, ensure_ascii=False)


def planner_response(num_questions: int) -> str:
    """Валидный ответ планировщика: N тем — по одной на блок.

    Формат плоский: список строк длиной ровно N, тема i — к блоку i.
    Поля `num_questions` в ответе модели нет — размер считает код, и второй
    источник правды о размере не нужен.
    """
    return json.dumps(
        {"topics": [f"тема {i + 1}" for i in range(num_questions)]},
        ensure_ascii=False,
    )


class _StubEmbeddings:
    """Заглушка эмбеддингов: тесты не векторизуют, но RAGService требует клиент.

    Без неё RAGService поднимает настоящий AsyncOpenAI — а он на машине с
    socks4-прокси в переменных окружения падает ещё на конструкторе.
    """

    async def embed(self, text: str) -> list[float]:
        return [0.0] * 8

    async def embed_batch(self, texts: list[str]) -> list[list[float]]:
        return [[0.0] * 8 for _ in texts]


class _StubLLM:
    """Заглушка LLM: тесты генерируют ответы через подставной chat_json."""


def _make_rag_with_chunks(material_ids: list[int], chunks_per_material: int = 12) -> RAGService:
    """RAGService с InMemoryVectorStore, где для каждого material_id лежат чанки.

    Подсовываем явный InMemoryVectorStore через DI — RAGService() по умолчанию
    читает VECTOR_STORE_BACKEND из env и может подсунуть PgVectorStore.

    У чанков проставлены номера страниц (примерно `CHUNKS_PER_PAGE` чанков на
    страницу): без них объём материала не считается, и размер теста в
    auto-режиме вывести нельзя.
    """
    store = InMemoryVectorStore()
    rag = RAGService(store=store, embeddings=_StubEmbeddings(), llm=_StubLLM())
    for mid in material_ids:
        for i in range(chunks_per_material):
            cid = f"{mid}:{uuid.uuid4().hex[:8]}"
            vec = np.random.rand(8).astype(np.float32)
            store._chunks[cid] = (
                f"текст чанка {i} для материала {mid}", vec, str(mid),
                i // CHUNKS_PER_PAGE + 1, None, i,
            )
    return rag


def _auto_size(chunks_per_material: int = 12) -> int:
    """Размер теста в auto-режиме: объём материала → страницы → вопросы.

    Столько же, сколько блоков попало в контекст: один вопрос — один блок,
    поэтому материал меньше расчётного размера даёт меньше вопросов.
    """
    pages = math.ceil(chunks_per_material / CHUNKS_PER_PAGE)
    return min(questions_for_pages(pages), chunks_per_material)


def _make_fake_llm(responses: list[str], planner: str | None = None) -> LLMClient:
    """LLMClient.chat_json: планировщик и генератор различаются по схеме.

    Схема у планировщика одна — с полем `topics`, у генератора — с `questions`.
    Планировщик вызывается **всегда** (тема нужна на каждый блок), поэтому его
    ответ либо задан явно (`planner`), либо собирается из схемы: в ней ровно N
    тем (`minItems = maxItems = N`).

    Ответы генератора — по очереди: первая попытка, вторая после замечания про
    микс. Если кончились — кидает.
    """
    llm = LLMClient.__new__(LLMClient)
    llm._model = "fake"
    llm._client = MagicMock()
    iter_resp = iter(responses)
    llm.calls = []  # type: ignore[attr-defined]

    async def fake_chat_json(user_message, *, validator, system_prompt=None, max_retries=3, schema=None, max_tokens=None):
        llm.calls.append({
            "user": user_message, "system": system_prompt, "schema": schema,
            "max_tokens": max_tokens,
        })
        props = set((schema or {}).get("properties", {}))
        if "topics" in props:
            n = schema["properties"]["topics"].get("maxItems") or 1
            raw = planner if planner is not None else json.dumps(
                {"topics": [f"тема {i + 1}" for i in range(n)]}, ensure_ascii=False,
            )
        else:
            try:
                raw = next(iter_resp)
            except StopIteration:
                raise RuntimeError("fake llm: out of responses")
        data = json.loads(raw)
        return validator(data)

    llm.chat_json = fake_chat_json  # type: ignore[method-assign]
    return llm


def _chunk_ids(rag: RAGService, mid: int) -> list[str]:
    """Chunk'ы материала в том же порядке, в каком их отдаёт store.

    Store отдаёт чанки по `ordinal` — по порядку документа. Именно в этом
    порядке генератор расставляет метки `C1, C2, …`, поэтому и здесь нужен
    тот же порядок, а не сортировка по id.
    """
    store = rag._store
    entries = [
        (entry[5], cid) for cid, entry in store._chunks.items()
        if entry[2] == str(mid)
    ]
    return [cid for _ordinal, cid in sorted(entries)]


def _mix_response(n: int, difficulty: str = "medium") -> str:
    """Ответ генератора: N вопросов ровно по миксу сложности.

    Микс считается тем же кодом, что и в генераторе, поэтому ответ совпадает
    с планом и принимается с первой попытки.
    """
    counts = question_mix(n, difficulty)
    return llm_response(
        counts["single_choice"], counts["multi_choice"], counts["open_answer"],
    )


class TestTestGenerator:
    @pytest.mark.asyncio
    async def test_generate_with_mocked_llm(self):
        rag = _make_rag_with_chunks([101, 202], chunks_per_material=4)
        llm = _make_fake_llm([llm_response(3, 2)])
        gen = TestGenerator(rag=rag, llm=llm)

        task = CreateTestTask(
            task_id="t1", test_id="T1",
            material_ids=[101, 202], title="Quiz", num_questions=5,
            difficulty="easy",
        )
        test = await gen.generate(task)
        assert isinstance(test, Test)
        assert test.title == "Тест по лекции"
        assert len(test.questions) == 5
        assert test.questions[0].options[test.questions[0].answer_key["correct_index"]] == "A"
        assert test.questions[0].answer_key["explanation"] == "потому что A"
        assert test.questions[0].key_points == []
        assert sum(1 for q in test.questions if q.type_question == "single_choice") == 3
        assert sum(1 for q in test.questions if q.type_question == "multi_choice") == 2

    @pytest.mark.asyncio
    async def test_generate_medium_mix(self):
        rag = _make_rag_with_chunks([101])
        llm = _make_fake_llm([llm_response(4, 3, 3)])
        gen = TestGenerator(rag=rag, llm=llm)

        task = CreateTestTask(
            task_id="t1", test_id="T1", material_ids=[101], title="Quiz",
            num_questions=10, difficulty="medium",
        )
        test = await gen.generate(task)
        assert len(test.questions) == 10
        assert sum(1 for q in test.questions if q.type_question == "open_answer") == 3
        assert sum(1 for q in test.questions if q.type_question == "multi_choice") == 3

    @pytest.mark.asyncio
    async def test_generate_hard_mix(self):
        rag = _make_rag_with_chunks([101])
        llm = _make_fake_llm([llm_response(1, 3, 6)])
        gen = TestGenerator(rag=rag, llm=llm)

        task = CreateTestTask(
            task_id="t1", test_id="T1", material_ids=[101], title="Quiz",
            num_questions=10, difficulty="hard",
        )
        test = await gen.generate(task)
        assert sum(1 for q in test.questions if q.type_question == "open_answer") == 6
        assert sum(1 for q in test.questions if q.type_question == "multi_choice") == 3
        assert sum(1 for q in test.questions if q.type_question == "single_choice") == 1

    @pytest.mark.asyncio
    async def test_multi_choice_keeps_correct_indexes(self):
        rag = _make_rag_with_chunks([101])
        llm = _make_fake_llm([llm_response(1, 3, 6)])
        gen = TestGenerator(rag=rag, llm=llm)

        task = CreateTestTask(
            task_id="t1", test_id="T1", material_ids=[101], title="Quiz",
            num_questions=10, difficulty="hard",
        )
        test = await gen.generate(task)
        multi = next(q for q in test.questions if q.type_question == "multi_choice")
        assert {multi.options[i] for i in multi.correct_indexes()} == {"A", "C"}
        assert sorted(multi.options) == ["A", "B", "C", "D", "E"]

    @pytest.mark.asyncio
    async def test_open_question_keeps_reference_answer(self):
        rag = _make_rag_with_chunks([101])
        llm = _make_fake_llm([llm_response(1, 3, 6)])
        gen = TestGenerator(rag=rag, llm=llm)

        task = CreateTestTask(
            task_id="t1", test_id="T1", material_ids=[101], title="Quiz",
            num_questions=10, difficulty="hard",
        )
        test = await gen.generate(task)
        open_q = next(q for q in test.questions if q.type_question == "open_answer")
        assert open_q.reference_answer() == "Эталонный ответ"
        assert open_q.criteria() == ["пункт 1", "пункт 2"]
        assert open_q.options == []

    @pytest.mark.asyncio
    async def test_prompt_lists_question_types(self):
        rag = _make_rag_with_chunks([101])
        llm = _make_fake_llm([llm_response(4, 3, 3)])
        gen = TestGenerator(rag=rag, llm=llm)

        task = CreateTestTask(
            task_id="t1", test_id="T1", material_ids=[101], title="Quiz",
            num_questions=10, difficulty="medium",
        )
        await gen.generate(task)
        system = llm.calls[1]["system"]
        for i, qtype in enumerate(spread_types(question_mix(10, "medium")), start=1):
            assert f"{i}. [{qtype}]" in system

    @pytest.mark.asyncio
    async def test_generator_passes_json_schema_to_llm(self):
        """Схема уходит в LLM: без неё модель отдаёт мусорный JSON."""
        rag = _make_rag_with_chunks([101])
        llm = _make_fake_llm([llm_response(4, 3, 3)])
        gen = TestGenerator(rag=rag, llm=llm)

        task = CreateTestTask(
            task_id="t1", test_id="T1", material_ids=[101], title="Quiz",
            num_questions=10, difficulty="medium",
        )
        await gen.generate(task)
        schema = llm.calls[1]["schema"]
        assert schema is not None
        assert schema["properties"]["questions"]["minItems"] == 10
        assert len(schema["properties"]["questions"]["items"]["anyOf"]) == 3

    @pytest.mark.asyncio
    async def test_wrong_mix_triggers_regeneration(self):
        """Микс ВЫШЕ плана (больше open_answer, чем просили) → вторая попытка.

        Модель навыдумала 8 открытых вопросов вместо 3 — это сбой модели, а
        не «материал не тянул», поэтому такая попытка не принимается.
        """
        rag = _make_rag_with_chunks([101])
        llm = _make_fake_llm([llm_response(0, 2, 8), llm_response(4, 3, 3)])
        gen = TestGenerator(rag=rag, llm=llm)

        task = CreateTestTask(
            task_id="t1", test_id="T1", material_ids=[101], title="Quiz",
            num_questions=10, difficulty="medium",
        )
        test = await gen.generate(task)
        assert len(test.questions) == 10
        # Вызовов три: планировщик, генератор, генератор после замечания.
        assert len(llm.calls) == 3
        assert "ВНИМАНИЕ" in llm.calls[2]["user"]

    @pytest.mark.asyncio
    async def test_persistent_wrong_mix_raises(self):
        """Две попытки с миксом выше плана → ValueError, а не тихая подмена."""
        rag = _make_rag_with_chunks([101])
        llm = _make_fake_llm([llm_response(0, 2, 8), llm_response(0, 2, 8)])
        gen = TestGenerator(rag=rag, llm=llm)

        task = CreateTestTask(
            task_id="t1", test_id="T1", material_ids=[101], title="Quiz",
            num_questions=10, difficulty="medium",
        )
        with pytest.raises(ValueError, match="question-type mix"):
            await gen.generate(task)

    @pytest.mark.asyncio
    async def test_generate_raises_if_material_not_indexed(self):
        rag = _make_rag_with_chunks([101])
        llm = _make_fake_llm([llm_response(3, 2)])
        gen = TestGenerator(rag=rag, llm=llm)

        task = CreateTestTask(
            task_id="t1", test_id="T1",
            material_ids=[101, 999], title="Quiz", num_questions=5,
        )
        with pytest.raises(ValueError, match="not indexed"):
            await gen.generate(task)

    @pytest.mark.asyncio
    async def test_auto_mode_calls_planner_first(self):
        """num_questions не задан → первым идёт планировщик, вторым генератор."""
        rag = _make_rag_with_chunks([101])
        expected = _auto_size()
        llm = _make_fake_llm([_mix_response(expected)])
        gen = TestGenerator(rag=rag, llm=llm)

        task = CreateTestTask(
            task_id="t1", test_id="T1", material_ids=[101], title="Quiz",
            num_questions=None, difficulty="medium",
        )
        test = await gen.generate(task)
        assert len(test.questions) == expected
        assert len(llm.calls) == 2
        # Первый вызов — планировщик: его схема про темы.
        planner_schema = llm.calls[0]["schema"]
        assert planner_schema is not None
        assert "topics" in planner_schema["properties"]
        # Размера в схеме планировщика нет — он считается кодом.
        assert "num_questions" not in planner_schema["properties"]
        # Второй вызов — генератор: у него questions.
        generator_schema = llm.calls[1]["schema"]
        assert generator_schema is not None
        assert "questions" in generator_schema["properties"]

    @pytest.mark.asyncio
    async def test_auto_mode_passes_topics_into_prompt(self):
        rag = _make_rag_with_chunks([101])
        expected = _auto_size()
        llm = _make_fake_llm([_mix_response(expected)])
        gen = TestGenerator(rag=rag, llm=llm)

        task = CreateTestTask(
            task_id="t1", test_id="T1", material_ids=[101], title="Quiz",
            num_questions=None, difficulty="medium",
        )
        await gen.generate(task)
        system = llm.calls[1]["system"]
        assert "тема 1" in system
        assert f"тема {expected}" in system

    @pytest.mark.asyncio
    async def test_auto_mode_size_comes_from_material_volume(self):
        """Размер в auto-режиме считает КОД по объёму материала.

        3 чанка (1 страница) → 3 вопроса; 9 чанков (3 страницы) → 7.
        """
        rag = _make_rag_with_chunks([101], chunks_per_material=3)
        llm = _make_fake_llm([_mix_response(3)])
        gen = TestGenerator(rag=rag, llm=llm)

        task = CreateTestTask(
            task_id="t1", test_id="T1", material_ids=[101], title="Quiz",
            num_questions=None, difficulty="medium",
        )
        test = await gen.generate(task)
        assert len(test.questions) == 3

    @pytest.mark.asyncio
    async def test_auto_mode_size_scales_with_material(self):
        """Больше материала — больше вопросов: размер растёт по объёму."""
        rag = _make_rag_with_chunks([101], chunks_per_material=9)
        expected = _auto_size(chunks_per_material=9)
        llm = _make_fake_llm([_mix_response(expected)])
        gen = TestGenerator(rag=rag, llm=llm)

        task = CreateTestTask(
            task_id="t1", test_id="T1", material_ids=[101], title="Quiz",
            num_questions=None, difficulty="medium",
        )
        test = await gen.generate(task)
        assert len(test.questions) == expected
        assert expected > 3

    @pytest.mark.asyncio
    async def test_generator_shuffles_answer_options(self):
        """Правильный вариант разводится по позициям, а сам вариант — тот же.

        Фикстура `llm_response` кладёт правильный ответ в позицию 0 у всех
        вопросов — как это делает LLM. После генерации перестановка в коде
        должна убрать этот перекос, не подменив сам правильный вариант.

        Микс `easy` на 8 вопросов — 6 single_choice + 2 multi_choice
        (генератор проверяет состав вопросов строго), поэтому позиции
        правильных ответов проверяем у single_choice.
        """
        rag = _make_rag_with_chunks([101])
        llm = _make_fake_llm([llm_response(6, 2)])
        gen = TestGenerator(rag=rag, llm=llm)

        task = CreateTestTask(
            task_id="t1", test_id="T1", material_ids=[101], title="Quiz",
            num_questions=8, difficulty="easy",
        )
        test = await gen.generate(task)

        single = [q for q in test.questions if q.type_question == "single_choice"]
        assert len(single) == 6
        positions = [q.answer_key["correct_index"] for q in single]
        assert any(p != 0 for p in positions), "позиции правильных ответов не развелись"
        # Правильный ВАРИАНТ остался тем же — переставили порядок, а не смысл.
        for q in single:
            assert q.options[q.answer_key["correct_index"]] == "A"
        # У multi_choice правильные варианты тоже остались на месте.
        for q in test.questions:
            if q.type_question == "multi_choice":
                assert {q.options[i] for i in q.correct_indexes()} == {"A", "C"}


# ============================================================================
# Деградация микса: лестница open_answer → multi_choice → single_choice
# ============================================================================

class TestMixDegradation:
    """Микс может ДЕГРАДИРОВАТЬ вниз по лестнице, но не расти вверх.

    Если из материала не получается содержательный открытый вопрос, его место
    занимает закрытый по сути — такой тест принимается, а в лог пишется, чем
    заменено. Расхождение, которое лестницей НЕ объясняется (модель
    навыдумала больше open_answer, чем просили) — сбой модели: ещё одна
    попытка, затем ошибка.
    """

    @pytest.mark.asyncio
    async def test_exact_mix_is_accepted(self):
        """Микс ровно по плану — принимается с первой попытки."""
        rag = _make_rag_with_chunks([101])
        llm = _make_fake_llm([llm_response(4, 3, 3)])
        gen = TestGenerator(rag=rag, llm=llm)

        task = CreateTestTask(
            task_id="t1", test_id="T1", material_ids=[101], title="Quiz",
            num_questions=10, difficulty="medium",
        )
        test = await gen.generate(task)
        assert len(test.questions) == 10
        # Два вызова: планировщик (темы) и генератор (вопросы).
        assert len(llm.calls) == 2
        assert sum(1 for q in test.questions if q.type_question == "open_answer") == 3

    @pytest.mark.asyncio
    async def test_mix_lower_than_plan_is_accepted(self):
        """Микс НИЖЕ плана по лестнице — принимается: тест лучше, чем никакой.

        План medium на 10 вопросов — 4 single / 3 multi / 3 open. Модель
        вернула 0 open, 5 multi, 5 single: недобор открытых ушёл вниз по
        лестнице.
        """
        rag = _make_rag_with_chunks([101])
        llm = _make_fake_llm([llm_response(5, 5, 0)])
        gen = TestGenerator(rag=rag, llm=llm)

        task = CreateTestTask(
            task_id="t1", test_id="T1", material_ids=[101], title="Quiz",
            num_questions=10, difficulty="medium",
        )
        test = await gen.generate(task)

        assert len(test.questions) == 10
        assert len(llm.calls) == 2
        assert sum(1 for q in test.questions if q.type_question == "open_answer") == 0
        assert sum(1 for q in test.questions if q.type_question == "multi_choice") == 5
        assert sum(1 for q in test.questions if q.type_question == "single_choice") == 5

    @pytest.mark.asyncio
    async def test_degradation_is_logged(self):
        """О деградации пишем в лог — видно, чем заменены открытые вопросы."""
        rag = _make_rag_with_chunks([101])
        llm = _make_fake_llm([llm_response(5, 5, 0)])
        gen = TestGenerator(rag=rag, llm=llm)

        task = CreateTestTask(
            task_id="t1", test_id="T1", material_ids=[101], title="Quiz",
            num_questions=10, difficulty="medium",
        )
        with _capture_logs("INFO") as records:
            await gen.generate(task)

        joined = "\n".join(records)
        assert "микс деградирован" in joined
        assert "open_answer 3 → 0" in joined

    @pytest.mark.asyncio
    async def test_mix_above_plan_is_rejected(self):
        """Микс ВЫШЕ плана — брак: модель навыдумала больше open_answer.

        План medium на 10 вопросов — 3 open. Модель вернула 8 open: такой
        микс лестницей не объясняется, поэтому вторая попытка, затем ошибка.
        """
        rag = _make_rag_with_chunks([101])
        llm = _make_fake_llm([llm_response(0, 2, 8), llm_response(0, 2, 8)])
        gen = TestGenerator(rag=rag, llm=llm)

        task = CreateTestTask(
            task_id="t1", test_id="T1", material_ids=[101], title="Quiz",
            num_questions=10, difficulty="medium",
        )
        with pytest.raises(ValueError, match="question-type mix"):
            await gen.generate(task)

        # Планировщик + две попытки генератора.
        assert len(llm.calls) == 3
        assert "ВНИМАНИЕ" in llm.calls[2]["user"]

    @pytest.mark.asyncio
    async def test_mix_above_plan_is_retried_then_fixed(self):
        """Первая попытка с миксом выше плана → вторая с правильным."""
        rag = _make_rag_with_chunks([101])
        llm = _make_fake_llm([llm_response(0, 2, 8), llm_response(4, 3, 3)])
        gen = TestGenerator(rag=rag, llm=llm)

        task = CreateTestTask(
            task_id="t1", test_id="T1", material_ids=[101], title="Quiz",
            num_questions=10, difficulty="medium",
        )
        test = await gen.generate(task)
        assert len(test.questions) == 10
        assert len(llm.calls) == 3
        assert sum(1 for q in test.questions if q.type_question == "open_answer") == 3


# ============================================================================
# Перенумерация вопросов готового теста (ids 1..N по порядку)
# ============================================================================

class TestQuestionRenumbering:
    """Backend выводит `question_id = uuid5(test_id, "q:" + порядковый номер)`.

    Значит, `id` у вопроса — это его ординал в тесте, и backend берёт его из
    поля `id` ответа ML. JSON Schema ограничивает `id` диапазоном 1..N, но не
    гарантирует ни уникальность, ни порядок: модель может вернуть [1,1,3] или
    [3,2,1]. Поэтому генератор перенумеровывает вопросы в 1..N по порядку
    списка."""

    @staticmethod
    def _payload_with_ids(ids: list[int], texts: list[str]) -> str:
        """Ответ LLM: типы как в миксе easy для N вопросов, но id — заданные.

        Типы чередуются по миксу `easy` (70 % single_choice / 30 % multi_choice),
        чтобы микс сошёлся и тест был принят с первой попытки.
        """
        counts = question_mix(len(ids), "easy")
        types = spread_types(counts)
        questions: list[dict] = []
        for qid, qtype, text in zip(ids, types, texts):
            if qtype == "single_choice":
                questions.append({
                    "id": qid, "type_question": "single_choice",
                    "options": ["A", "B", "C", "D"], "text": text,
                    "answer_key": {"correct_index": 0, "explanation": "A"},
                    "key_points": [], "source_chunk_ref": "C1",
                })
            else:
                questions.append({
                    "id": qid, "type_question": "multi_choice",
                    "options": ["A", "B", "C", "D", "E"], "text": text,
                    "answer_key": {"correct_indexes": [0, 2], "explanation": "A и C"},
                    "key_points": [], "source_chunk_ref": "C1",
                })
        return json.dumps(
            {"title": "Тест по лекции", "questions": questions}, ensure_ascii=False,
        )

    @pytest.mark.asyncio
    async def test_ids_are_renumbered_to_1_n(self):
        """LLM вернула дубли и не по порядку — ids всё равно 1..N."""
        rag = _make_rag_with_chunks([101])
        payload = self._payload_with_ids([3, 1, 1], ["Первый?", "Второй?", "Третий?"])
        llm = _make_fake_llm([payload])
        gen = TestGenerator(rag=rag, llm=llm)

        task = CreateTestTask(
            task_id="t1", test_id="T1", material_ids=[101], title="Quiz",
            num_questions=3, difficulty="easy",
        )
        test = await gen.generate(task)
        assert [q.id for q in test.questions] == [1, 2, 3]

    @pytest.mark.asyncio
    async def test_renumbering_keeps_question_order(self):
        """Перенумерация не переставляет сами вопросы — только их id."""
        rag = _make_rag_with_chunks([101])
        payload = self._payload_with_ids([7, 2], ["Первый?", "Второй?"])
        llm = _make_fake_llm([payload])
        gen = TestGenerator(rag=rag, llm=llm)

        task = CreateTestTask(
            task_id="t1", test_id="T1", material_ids=[101], title="Quiz",
            num_questions=2, difficulty="easy",
        )
        test = await gen.generate(task)
        assert [q.text for q in test.questions] == ["Первый?", "Второй?"]
        assert [q.id for q in test.questions] == [1, 2]

    @pytest.mark.asyncio
    async def test_renumbered_ids_are_published(self):
        """В ответе на backend уходят уже перенумерованные id."""
        rag = _make_rag_with_chunks([101])
        expected = _auto_size()
        llm = _make_fake_llm([_mix_response(expected)])
        gen = TestGenerator(rag=rag, llm=llm)

        result = await process_create_test(
            {
                "task_id": "t1", "test_id": "T1",
                "material_ids": [101], "title": "Quiz",
            },
            rag, generator=gen,
        )
        assert result["status"] == "ok"
        ids = [q["id"] for q in result["test"]["questions"]]
        assert ids == list(range(1, expected + 1))


# ============================================================================
# Привязка вопроса к источнику (source_chunk_id)
# ============================================================================

class TestSourceChunkBinding:
    """Вопрос привязан к блоку из плана — позиционно, а не по ответу модели.

    Модель в моке отвечает одной и той же меткой на все вопросы: код обязан
    переписать её на блок из плана (вопрос *i* — блок *i*).
    """

    @pytest.mark.asyncio
    async def test_chunk_ref_is_mapped_to_chunk_id(self):
        """Метка блока разворачивается в UUID настоящего чанка."""
        rag = _make_rag_with_chunks([101], chunks_per_material=3)
        llm = _make_fake_llm([llm_response(2, 1, 0, chunk_ref="C2")])
        gen = TestGenerator(rag=rag, llm=llm)

        task = CreateTestTask(
            task_id="t1", test_id="T1", material_ids=[101], title="Quiz",
            num_questions=3, difficulty="easy",
        )
        test = await gen.generate(task)

        expected = {normalize_chunk_id(cid) for cid in _chunk_ids(rag, 101)}
        assert {q.source_chunk_id for q in test.questions} == expected

    @pytest.mark.asyncio
    async def test_questions_are_bound_to_different_blocks(self):
        """У каждого вопроса свой блок: все вопросы на один чанк — брак."""
        rag = _make_rag_with_chunks([101], chunks_per_material=3)
        llm = _make_fake_llm([llm_response(2, 1, 0, chunk_ref="C2")])
        gen = TestGenerator(rag=rag, llm=llm)

        task = CreateTestTask(
            task_id="t1", test_id="T1", material_ids=[101], title="Quiz",
            num_questions=3, difficulty="easy",
        )
        test = await gen.generate(task)

        ids = [q.source_chunk_id for q in test.questions]
        assert all(ids), "у каждого вопроса должен быть блок-источник"
        assert len(set(ids)) == 3

    @pytest.mark.asyncio
    async def test_unknown_chunk_ref_is_bound_to_planned_block(self):
        """Метка вне нашего списка — не привязка к чужому чанку: код берёт
        блок из плана, вопрос остаётся с источником."""
        rag = _make_rag_with_chunks([101], chunks_per_material=3)
        llm = _make_fake_llm([llm_response(2, 1, 0, chunk_ref="C999")])
        gen = TestGenerator(rag=rag, llm=llm)

        task = CreateTestTask(
            task_id="t1", test_id="T1", material_ids=[101], title="Quiz",
            num_questions=3, difficulty="easy",
        )
        test = await gen.generate(task)
        assert all(q.source_chunk_id for q in test.questions)

    @pytest.mark.asyncio
    async def test_digest_marks_every_chunk(self):
        """Каждый отобранный блок помечен меткой — по ней LLM выбирает источник."""
        rag = _make_rag_with_chunks([101, 202], chunks_per_material=2)
        llm = _make_fake_llm([llm_response(3, 1, 0)])
        gen = TestGenerator(rag=rag, llm=llm)

        task = CreateTestTask(
            task_id="t1", test_id="T1", material_ids=[101, 202], title="Quiz",
            num_questions=4, difficulty="easy",
        )
        await gen.generate(task)
        digest = llm.calls[1]["user"]
        for ref in ("C1", "C2", "C3", "C4"):
            assert f"[{ref}]" in digest

    @pytest.mark.asyncio
    async def test_schema_offers_only_real_refs(self):
        """В enum схемы попадают только метки блоков из контекста."""
        rag = _make_rag_with_chunks([101], chunks_per_material=2)
        llm = _make_fake_llm([llm_response(1, 1, 0)])
        gen = TestGenerator(rag=rag, llm=llm)

        task = CreateTestTask(
            task_id="t1", test_id="T1", material_ids=[101], title="Quiz",
            num_questions=2, difficulty="easy",
        )
        await gen.generate(task)
        schema = llm.calls[1]["schema"]
        branch = schema["properties"]["questions"]["items"]["anyOf"][0]
        assert branch["properties"]["source_chunk_ref"]["enum"] == ["C1", "C2"]


# ============================================================================
# process_create_test — handler
# ============================================================================

class TestProcessCreateTest:
    @pytest.mark.asyncio
    async def test_ok(self):
        rag = _make_rag_with_chunks([101])
        # Контракт v4.1: числа вопросов в задаче нет — размер считает код
        # по объёму материала, поэтому первым идёт ответ планировщика (темы
        # на N вопросов), вторым — генератор (микс medium = 2/1/1 на 3).
        expected = _auto_size()
        llm = _make_fake_llm([_mix_response(expected)])
        gen = TestGenerator(rag=rag, llm=llm)
        task_dict = {
            "task_id": "t1", "test_id": "T1",
            "material_ids": [101], "title": "Quiz",
            "difficulty": "medium",
        }
        result = await process_create_test(task_dict, rag, generator=gen)
        assert result["status"] == "ok"
        assert result["task_id"] == "t1"
        assert "type" not in result
        assert "test" in result
        assert len(result["test"]["questions"]) == expected

    @pytest.mark.asyncio
    async def test_auto_mode_reports_actual_count(self):
        """ML сам выбрал размер — backend узнаёт фактическое число по массиву вопросов.

        Контракт v4.1: числа вопросов в задаче нет вовсе, размер считает
        код по объёму материала."""
        rag = _make_rag_with_chunks([101])
        expected = _auto_size()
        llm = _make_fake_llm([_mix_response(expected)])
        gen = TestGenerator(rag=rag, llm=llm)
        task_dict = {
            "task_id": "t1", "test_id": "T1",
            "material_ids": [101], "title": "Quiz",
            "difficulty": "medium",
        }
        result = await process_create_test(task_dict, rag, generator=gen)
        assert result["status"] == "ok"
        assert len(result["test"]["questions"]) == expected

    @pytest.mark.asyncio
    async def test_invalid_payload_returns_error(self):
        rag = _make_rag_with_chunks([101])
        bad = {"task_id": "t1"}  # без material_ids, title
        result = await process_create_test(bad, rag)
        assert result["status"] == "error"
        assert "invalid" in result["error"].lower()

    @pytest.mark.asyncio
    async def test_legacy_amount_questions_is_ignored(self):
        """Старый payload с `amountQuestions: 31` не должен ронять задачу:
        поля размера в контракте больше нет — лишний ключ просто игнорируется."""
        rag = _make_rag_with_chunks([101])
        task_dict = {
            "task_id": "t1", "test_id": "T1",
            "material_ids": [101], "title": "Quiz", "amountQuestions": 31,
        }
        expected = _auto_size()
        llm = _make_fake_llm([_mix_response(expected)])
        gen = TestGenerator(rag=rag, llm=llm)
        result = await process_create_test(task_dict, rag, generator=gen)
        assert result["status"] == "ok"
        assert len(result["test"]["questions"]) == expected

    @pytest.mark.asyncio
    async def test_size_is_derived_from_material_not_backend(self):
        """Размер целиком определяет объём материала: backend в выборе не участвует."""
        rag = _make_rag_with_chunks([101], chunks_per_material=9)
        expected = _auto_size(chunks_per_material=9)
        llm = _make_fake_llm([_mix_response(expected)])
        gen = TestGenerator(rag=rag, llm=llm)
        task_dict = {
            "task_id": "t1", "test_id": "T1",
            "material_ids": [101], "title": "Quiz", "difficulty": "medium",
        }
        result = await process_create_test(task_dict, rag, generator=gen)
        assert result["status"] == "ok"
        assert len(result["test"]["questions"]) == expected

    @pytest.mark.asyncio
    async def test_planner_schema_has_no_size_field(self):
        """В схеме планировщика поля размера нет — размер считает код.

        Число тем в схеме — ровно N (столько вопросов вышло из объёма
        материала): constrained decoding не даст вернуть другое число.
        """
        rag = _make_rag_with_chunks([101])
        expected = _auto_size()
        llm = _make_fake_llm([_mix_response(expected)])
        gen = TestGenerator(rag=rag, llm=llm)
        task_dict = {
            "task_id": "t1", "test_id": "T1",
            "material_ids": [101], "title": "Quiz", "difficulty": "medium",
        }
        await process_create_test(task_dict, rag, generator=gen)
        planner_schema = llm.calls[0]["schema"]
        assert "num_questions" not in planner_schema["properties"]
        assert planner_schema["properties"]["topics"]["maxItems"] == expected
        assert planner_schema["properties"]["topics"]["minItems"] == expected

    @pytest.mark.asyncio
    async def test_legacy_amount_questions_does_not_reach_planner(self):
        """Поле `amount_questions` в payload'е не влияет на размер:
        размер считает код по объёму материала."""
        rag = _make_rag_with_chunks([101], chunks_per_material=9)
        expected = _auto_size(chunks_per_material=9)
        llm = _make_fake_llm([_mix_response(expected)])
        gen = TestGenerator(rag=rag, llm=llm)
        task_dict = {
            "task_id": "t1", "test_id": "T1",
            "material_ids": [101], "title": "Quiz",
            "difficulty": "medium", "amount_questions": "min",
        }
        result = await process_create_test(task_dict, rag, generator=gen)
        assert result["status"] == "ok"
        assert len(result["test"]["questions"]) == expected
        planner_schema = llm.calls[0]["schema"]
        assert "num_questions" not in planner_schema["properties"]

    @pytest.mark.asyncio
    async def test_explicit_num_questions_still_plans_topics(self):
        """Явное число вопросов (внутренний вызов) — планировщик всё равно зовём.

        Тема нужна на каждый блок: без неё вопросы строятся по одному блоку
        несколько раз и получаются одинаковыми.
        """
        rag = _make_rag_with_chunks([101])
        llm = _make_fake_llm([llm_response(3, 2)])
        gen = TestGenerator(rag=rag, llm=llm)
        task = CreateTestTask(
            task_id="t1", test_id="T1", material_ids=[101], title="Quiz",
            num_questions=5, difficulty="easy",
        )
        await gen.generate(task)
        # Два вызова: планировщик (темы) и генератор (вопросы).
        assert len(llm.calls) == 2
        planner_schema = llm.calls[0]["schema"]
        assert planner_schema is not None
        assert "topics" in planner_schema["properties"]
        assert planner_schema["properties"]["topics"]["maxItems"] == 5

    @pytest.mark.asyncio
    async def test_llm_failure_returns_error(self):
        rag = _make_rag_with_chunks([101])
        # LLM, который всегда падает
        llm = LLMClient.__new__(LLMClient)
        llm._model = "fake"
        llm._client = MagicMock()

        async def boom(*args, **kwargs):
            raise RuntimeError("LLM down")
        llm.chat_json = boom  # type: ignore[method-assign]
        gen = TestGenerator(rag=rag, llm=llm)

        task_dict = {
            "task_id": "t1", "test_id": "T1",
            "material_ids": [101], "title": "Quiz", "num_questions": 5,
        }
        result = await process_create_test(task_dict, rag, generator=gen)
        assert result["status"] == "error"
        assert "LLM down" in result["error"]
        assert result["test_id"] == "T1"


# ============================================================================
# parse_task для create_test
# ============================================================================

class TestParseCreateTest:
    def test_roundtrip(self):
        original = CreateTestTask(
            task_id="t1", test_id="T1", material_ids=["1", "2", "3"],
            title="Quiz", difficulty="hard",
        )
        parsed = parse_task(original.to_json(), "create_test")
        assert isinstance(parsed, CreateTestTask)
        assert parsed.material_ids == ["1", "2", "3"]
        assert parsed.difficulty == "hard"
        assert parsed.num_questions is None

    def test_missing_num_questions_means_auto(self):
        parsed = CreateTestTask.from_dict({
            "task_id": "t1", "test_id": "T1", "title": "X", "material_ids": ["1"],
        })
        assert parsed.num_questions is None

    def test_amount_questions_is_ignored(self):
        """Legacy-camelCase `amountQuestions` из payload'а игнорируется:
        поля размера в контракте больше нет."""
        parsed = CreateTestTask.from_dict({
            "task_id": "t1", "test_id": "T1", "title": "X", "material_ids": ["1"],
            "amountQuestions": 12,
        })
        assert parsed.num_questions is None

    def test_amount_questions_field_is_ignored(self):
        """Контрактное имя `amount_questions` — такой же неизвестный ключ,
        как и любой другой лишний: разбор проходит, размер не применяется."""
        parsed = CreateTestTask.from_dict({
            "task_id": "t1", "test_id": "T1", "title": "X", "material_ids": ["1"],
            "amount_questions": "medium",
        })
        assert parsed.num_questions is None

    def test_amount_questions_absent_means_auto(self):
        parsed = CreateTestTask.from_dict({
            "task_id": "t1", "test_id": "T1", "title": "X", "material_ids": ["1"],
        })
        assert parsed.num_questions is None

    def test_invalid_amount_questions_does_not_break_parsing(self):
        """Мусор в лишнем поле не роняет разбор — поле просто игнорируется."""
        parsed = CreateTestTask.from_dict({
            "task_id": "t1", "test_id": "T1", "title": "X", "material_ids": ["1"],
            "amount_questions": "huge",
        })
        assert parsed.num_questions is None

    def test_min_sentinel_means_auto(self):
        parsed = CreateTestTask.from_dict({
            "task_id": "t1", "test_id": "T1", "title": "X", "material_ids": ["1"],
            "amountQuestions": "min",
        })
        assert parsed.num_questions is None

    def test_legacy_num_questions_is_ignored(self):
        """В Redis Streams остались payload'ы прежнего формата — читаем их
        без падения, но число вопросов не применяем (v4.1)."""
        parsed = CreateTestTask.from_dict({
            "task_id": "t1", "test_id": "T1", "title": "X", "material_ids": ["1"],
            "num_questions": 7,
        })
        assert parsed.num_questions is None

    def test_explicit_null_means_auto(self):
        parsed = CreateTestTask.from_dict({
            "task_id": "t1", "test_id": "T1", "title": "X", "material_ids": ["1"],
            "num_questions": None,
        })
        assert parsed.num_questions is None

    def test_missing_material_ids_raises(self):
        with pytest.raises(ValueError):
            CreateTestTask.from_dict({
                "task_id": "t1", "test_id": "T1", "title": "X",
                "num_questions": 5,
            })

    def test_empty_material_ids_raises(self):
        with pytest.raises(ValueError):
            CreateTestTask.from_dict({
                "task_id": "t1", "test_id": "T1", "title": "X",
                "material_ids": [], "num_questions": 5,
            })


# ============================================================================
# TestQuestion — нормализация ответа LLM
# ============================================================================

class TestTestQuestionNormalisation:
    def test_key_points_is_flat_list(self):
        """Каноническая форма: key_points — список опорных пунктов."""
        q = TestQuestion.from_dict({
            "id": 1, "type_question": "open_answer", "options": [],
            "text": "Опишите RAG",
            "answer_key": {"reference_answer": "Эталон", "explanation": "пояснение"},
            "key_points": ["пункт 1", "пункт 2"],
        })
        assert q.criteria() == ["пункт 1", "пункт 2"]
        assert q.explanation() == "пояснение"
        assert q.to_dict()["key_points"] == ["пункт 1", "пункт 2"]

    def test_criteria_from_answer_key_moved_to_key_points(self):
        """LLM часто кладёт criteria в answer_key — судья читает key_points."""
        q = TestQuestion.from_dict({
            "id": 1, "type_question": "open_answer", "options": [],
            "text": "Опишите RAG",
            "answer_key": {
                "reference_answer": "Эталон",
                "criteria": ["пункт 1", "пункт 2"],
            },
            "key_points": [],
        })
        assert q.criteria() == ["пункт 1", "пункт 2"]
        assert "criteria" not in q.answer_key
        assert q.reference_answer() == "Эталон"

    def test_legacy_key_points_object_is_accepted(self):
        """Старая форма {points, explanation, criteria} ещё может прийти из Redis."""
        q = TestQuestion.from_dict({
            "id": 1, "type_question": "open_answer", "options": [],
            "text": "Опишите RAG",
            "answer_key": {"reference_answer": "Эталон"},
            "key_points": {"points": 2, "explanation": "пояснение", "criteria": ["пункт 1"]},
        })
        assert q.criteria() == ["пункт 1"]
        assert q.explanation() == "пояснение"

    def test_normalised_question_serialises_with_criteria_in_key_points(self):
        q = TestQuestion.from_dict({
            "id": 1, "type_question": "open_answer", "options": [],
            "text": "Опишите RAG",
            "answer_key": {"reference_answer": "Эталон", "criteria": ["пункт 1"]},
            "key_points": [],
        })
        dumped = q.to_dict()
        assert dumped["key_points"] == ["пункт 1"]
        # Контракт v4.1: эталон наружу ВЫХОДИТ — но без `criteria`: criteria
        # живёт только в key_points.
        assert dumped["answer_key"] == {"reference_answer": "Эталон"}

    def test_source_chunk_id_is_kept_and_ref_is_not_published(self):
        """Метка блока — внутренняя, наружу уходит UUID чанка."""
        q = TestQuestion.from_dict({
            "id": 1, "type_question": "single_choice",
            "options": ["A", "B"], "text": "Что верно?",
            "answer_key": {"correct_index": 0},
            "key_points": [],
            "source_chunk_ref": "C7",
            "source_chunk_id": "11111111-2222-3333-4444-555555555555",
        })
        dumped = q.to_dict()
        assert dumped["source_chunk_id"] == "11111111-2222-3333-4444-555555555555"
        assert "source_chunk_ref" not in dumped

    def test_multi_choice_indexes_sorted(self):
        q = TestQuestion.from_dict({
            "id": 1, "type_question": "multi_choice",
            "options": ["A", "B", "C", "D"],
            "text": "Что верно?",
            "answer_key": {"correct_indexes": [2, 0], "explanation": "пояснение"},
            "key_points": [],
        })
        assert q.correct_indexes() == [0, 2]
        assert q.answer_key["correct_indexes"] == [0, 2]

    def test_multi_choice_needs_at_least_two_indexes(self):
        with pytest.raises(ValueError, match="correct indexes"):
            TestQuestion.from_dict({
                "id": 1, "type_question": "multi_choice",
                "options": ["A", "B", "C", "D"],
                "text": "Что верно?",
                "answer_key": {"correct_indexes": [1]},
                "key_points": [],
            })

    def test_multi_choice_rejects_duplicates(self):
        with pytest.raises(ValueError, match="duplicates"):
            TestQuestion.from_dict({
                "id": 1, "type_question": "multi_choice",
                "options": ["A", "B", "C", "D"],
                "text": "Что верно?",
                "answer_key": {"correct_indexes": [1, 1]},
                "key_points": [],
            })

    def test_multi_choice_rejects_index_out_of_range(self):
        with pytest.raises(ValueError, match="out of range"):
            TestQuestion.from_dict({
                "id": 1, "type_question": "multi_choice",
                "options": ["A", "B"],
                "text": "Что верно?",
                "answer_key": {"correct_indexes": [0, 5]},
                "key_points": [],
            })

    def test_multi_choice_without_answer_key_raises(self):
        with pytest.raises(ValueError, match="correct_indexes"):
            TestQuestion.from_dict({
                "id": 1, "type_question": "multi_choice",
                "options": ["A", "B", "C", "D"],
                "text": "Что верно?",
                "answer_key": {},
                "key_points": [],
            })

    def test_multi_choice_serialises_indexes(self):
        """Контракт v4.1: эталон multi_choice выходит наружу — backend пишет
        его в `test_questions.answer_key`."""
        q = TestQuestion.from_dict({
            "id": 1, "type_question": "multi_choice",
            "options": ["A", "B", "C", "D"],
            "text": "Что верно?",
            "answer_key": {"correct_indexes": [0, 3], "explanation": "пояснение"},
            "key_points": [],
        })
        assert q.correct_indexes() == [0, 3]
        assert q.answer_key["explanation"] == "пояснение"
        dumped = q.to_dict()
        assert dumped["answer_key"] == {
            "correct_indexes": [0, 3], "explanation": "пояснение",
        }
        assert dumped["options"] == ["A", "B", "C", "D"]

    def test_unknown_type_raises(self):
        with pytest.raises(ValueError, match="unknown type_question"):
            TestQuestion.from_dict({
                "id": 1, "type_question": "true_false", "options": ["A", "B"],
                "text": "Вопрос?",
                "answer_key": {"correct_index": 0},
                "key_points": [],
            })


# ============================================================================
# Промт-гард: служебный мусор не материал
# ============================================================================

class TestServiceGarbageGuard:
    """Материалы — PDF-лекции из LMS: шапка приказа, разделители, оглавление.

    Без явного запрета модель спрашивает «в каком ведомстве выдан документ».
    """

    def test_prompt_has_service_garbage_block(self):
        prompt = _system_prompt(10, "medium", spread_types(question_mix(10, "medium")), None)
        assert "ЧТО НЕ ЯВЛЯЕТСЯ МАТЕРИАЛОМ" in prompt

    def test_prompt_mentions_row_marker(self):
        """Служебная пометка «(1 row)» названа прямо — модель её узнаёт."""
        prompt = _system_prompt(10, "medium", spread_types(question_mix(10, "medium")), None)
        assert "(1 row)" in prompt

    def test_prompt_forbids_questions_about_service_text(self):
        prompt = _system_prompt(10, "medium", spread_types(question_mix(10, "medium")), None)
        assert "Не задавай вопросов про служебный текст" in prompt
        assert "в каком ведомстве выдан документ" in prompt

    def test_prompt_forbids_taking_facts_from_service_block(self):
        prompt = _system_prompt(10, "medium", spread_types(question_mix(10, "medium")), None)
        assert "Не бери из служебного блока НИ ОДНОГО факта" in prompt

    def test_prompt_lists_service_noise_examples(self):
        prompt = _system_prompt(10, "medium", spread_types(question_mix(10, "medium")), None)
        assert "МИНИСТЕРСТВО" in prompt
        assert "номера страниц" in prompt
        assert "точечными лидерами" in prompt

    def test_guard_block_sits_before_requirements(self):
        """Блок идёт между «СЛОЖНОСТЬ» и «ТРЕБОВАНИЯ К КАЖДОМУ ВОПРОСУ»."""
        prompt = _system_prompt(10, "medium", spread_types(question_mix(10, "medium")), None)
        assert prompt.index("=== СЛОЖНОСТЬ") < prompt.index("=== ЧТО НЕ ЯВЛЯЕТСЯ МАТЕРИАЛОМ")
        assert prompt.index("=== ЧТО НЕ ЯВЛЯЕТСЯ МАТЕРИАЛОМ") < prompt.index("=== ТРЕБОВАНИЯ К КАЖДОМУ ВОПРОСУ")

    def test_prompt_has_ordering_requirement(self):
        """Пункт 12: порядок вопросов — ровно как в плане, тему и блок не менять."""
        prompt = _system_prompt(10, "medium", spread_types(question_mix(10, "medium")), None)
        assert "12. Порядок вопросов в ответе — ровно как в плане" in prompt
        assert "Тему и блок из плана не меняй" in prompt

    def test_requirement_numbering_unchanged(self):
        """Нумерация существующих правил 1..14 не сдвинулась."""
        prompt = _system_prompt(10, "medium", spread_types(question_mix(10, "medium")), None)
        for i in range(1, 15):
            assert f"\n{i}. " in prompt


# ============================================================================
# Уровни сложности по таксономии Блума
# ============================================================================

class TestBloomDifficulty:
    """Сложность привязана к таксономии Блума: глубина, а не тип вопроса."""

    def test_all_three_levels_present(self):
        assert set(_DIFFICULTY_TEXT) == {"easy", "medium", "hard"}

    def test_easy_is_remembering_level(self):
        text = _DIFFICULTY_TEXT["easy"]
        assert "Блум" in text
        assert "запомнить" in text
        assert "remembering" in text

    def test_medium_is_understanding_applying_level(self):
        text = _DIFFICULTY_TEXT["medium"]
        assert "Блум" in text
        assert "понять и применить" in text
        assert "understanding" in text
        assert "applying" in text

    def test_hard_is_analyzing_evaluating_level(self):
        text = _DIFFICULTY_TEXT["hard"]
        assert "Блум" in text
        assert "проанализировать и оценить" in text
        assert "analyzing" in text
        assert "evaluating" in text

    def test_easy_keeps_old_meaning(self):
        """Старый смысл сохранён: термин/определение/формула + короткий ответ."""
        text = _DIFFICULTY_TEXT["easy"]
        assert "термин" in text
        assert "определение" in text
        assert "формула" in text
        assert "коротким ответом" in text

    def test_medium_keeps_old_meaning(self):
        text = _DIFFICULTY_TEXT["medium"]
        assert "применить" in text
        assert "сравнить" in text
        assert "пример" in text
        assert "два шага" in text

    def test_hard_keeps_old_meaning(self):
        text = _DIFFICULTY_TEXT["hard"]
        assert "нестандартный пример" in text
        assert "следствие" in text
        assert "противоречие" in text
        assert "две темы" in text

    def test_difficulty_text_goes_into_prompt(self):
        for level in ("easy", "medium", "hard"):
            prompt = _system_prompt(10, level, spread_types(question_mix(10, level)), None)
            assert _DIFFICULTY_TEXT[level] in prompt


# ============================================================================
# Перемешивание пар «блок + тема»
# ============================================================================

class TestTopicBlockPairing:
    """Тема и её блок не расходятся: перемешиваются пары, а не темы одни."""

    @pytest.mark.asyncio
    async def test_topic_stays_with_its_block(self):
        """Тема k планировщика принадлежит блоку Ck — и после перемешивания.

        Планировщик отдаёт темы по порядку блоков (тема i — к блоку i), а
        генератор перемешивает пары «блок + тема». Если бы перемешались только
        темы, вопрос уехал бы в чужой блок.
        """
        rag = _make_rag_with_chunks([101], chunks_per_material=8)
        expected_n = 8
        llm = _make_fake_llm([_mix_response(expected_n)])
        gen = TestGenerator(rag=rag, llm=llm, seed=17)

        task = CreateTestTask(
            task_id="t1", test_id="T1", material_ids=[101], title="Quiz",
            num_questions=expected_n, difficulty="medium",
        )
        await gen.generate(task)

        system = llm.calls[1]["system"]
        lines = [line for line in system.splitlines() if "| блок " in line]
        assert len(lines) == expected_n
        pairs = {
            (line.split("«")[1].split("»")[0], line.split("| блок ")[1].strip())
            for line in lines
        }
        # Тема k — к блоку Ck: ни одна пара не «поехала».
        assert pairs == {
            (f"тема {k}", f"C{k}") for k in range(1, expected_n + 1)
        }


# ============================================================================
# Порядок тем в промпте генератора
# ============================================================================

class TestTopicOrderInPrompt:
    @pytest.mark.asyncio
    async def test_every_topic_appears_in_prompt(self):
        """В промпт попадает тема на каждый вопрос — ни одна не потеряна."""
        rag = _make_rag_with_chunks([101], chunks_per_material=4)
        expected_n = _auto_size(chunks_per_material=4)
        llm = _make_fake_llm([_mix_response(expected_n)])
        gen = TestGenerator(rag=rag, llm=llm)

        task = CreateTestTask(
            task_id="t1", test_id="T1", material_ids=[101], title="Quiz",
            num_questions=None, difficulty="medium",
        )
        await gen.generate(task)
        system = llm.calls[1]["system"]
        lines = [line for line in system.splitlines() if "тема:" in line]
        assert len(lines) == expected_n
        topics_in_order = [line.split("«")[1].split("»")[0] for line in lines]
        assert sorted(topics_in_order) == sorted(
            [f"тема {i + 1}" for i in range(expected_n)]
        )

    @pytest.mark.asyncio
    async def test_question_types_stay_bound_to_positions(self):
        """Типы вопросов остаются как дал spread_types."""
        rag = _make_rag_with_chunks([101], chunks_per_material=4)
        expected_n = _auto_size(chunks_per_material=4)
        llm = _make_fake_llm([_mix_response(expected_n)])
        gen = TestGenerator(rag=rag, llm=llm)

        task = CreateTestTask(
            task_id="t1", test_id="T1", material_ids=[101], title="Quiz",
            num_questions=None, difficulty="medium",
        )
        await gen.generate(task)
        system = llm.calls[1]["system"]
        expected = spread_types(question_mix(expected_n, "medium"))
        for i, qtype in enumerate(expected, start=1):
            assert f"{i}. [{qtype}]" in system


# ============================================================================
# Лимит вариантов ответа (MAX_OPTIONS)
# ============================================================================

class TestMaxOptions:
    """Вариантов ответа — не больше MAX_OPTIONS.

    Правило держится в трёх местах: промпт, JSON Schema и детерминированная
    проверка ответа. Проверка в коде — главная: схема у провайдера может
    деградировать до `json_object` и тогда не ограничивает ничего.
    """

    def test_prompt_states_the_limit(self):
        prompt = _system_prompt(5, "medium", ["single_choice"] * 5, None)
        assert f"не больше {MAX_OPTIONS} вариантов" in prompt

    def test_prompt_forbids_six_options(self):
        prompt = _system_prompt(5, "medium", ["multi_choice"] * 5, None)
        assert "4-5 вариантов" in prompt
        assert "Шесть и больше — брак" in prompt

    def test_schema_caps_options(self):
        schema = _question_schema(6, question_mix(6, "medium"), ["C1"])
        branches = schema["properties"]["questions"]["items"]["anyOf"]
        for branch in branches:
            options = branch["properties"]["options"]
            assert options["maxItems"] <= MAX_OPTIONS

    def test_example_in_prompt_shows_five_options(self):
        """Пример в промпте — не больше MAX_OPTIONS: модель копирует пример."""
        prompt = _system_prompt(5, "medium", ["multi_choice"] * 5, None)
        assert "<вариант F>" not in prompt

    @pytest.mark.asyncio
    async def test_five_options_are_accepted(self):
        rag = _make_rag_with_chunks([101])
        llm = _make_fake_llm([llm_response(1, 1, 0, multi_options=5)])
        gen = TestGenerator(rag=rag, llm=llm)

        task = CreateTestTask(
            task_id="t1", test_id="T1", material_ids=[101], title="Quiz",
            num_questions=2, difficulty="easy",
        )
        test = await gen.generate(task)
        multi = [q for q in test.questions if q.type_question == "multi_choice"]
        assert multi and all(len(q.options) == 5 for q in multi)

    @pytest.mark.asyncio
    async def test_six_options_trigger_regeneration(self):
        """Шесть вариантов — брак: вторая попытка с уточнением, а не тихий брак."""
        rag = _make_rag_with_chunks([101])
        llm = _make_fake_llm([
            llm_response(1, 1, 0, multi_options=6),
            llm_response(1, 1, 0, multi_options=5),
        ])
        gen = TestGenerator(rag=rag, llm=llm)

        task = CreateTestTask(
            task_id="t1", test_id="T1", material_ids=[101], title="Quiz",
            num_questions=2, difficulty="easy",
        )
        test = await gen.generate(task)
        # Планировщик + две попытки генератора.
        assert len(llm.calls) == 3
        assert "ВНИМАНИЕ" in llm.calls[2]["user"]
        assert f"больше {MAX_OPTIONS}" in llm.calls[2]["user"]
        multi = [q for q in test.questions if q.type_question == "multi_choice"]
        assert all(len(q.options) == 5 for q in multi)

    @pytest.mark.asyncio
    async def test_persistent_six_options_raise(self):
        """Две попытки с шестью вариантами → ValueError, а не «как получилось»."""
        rag = _make_rag_with_chunks([101])
        llm = _make_fake_llm([
            llm_response(1, 1, 0, multi_options=6),
            llm_response(1, 1, 0, multi_options=6),
        ])
        gen = TestGenerator(rag=rag, llm=llm)

        task = CreateTestTask(
            task_id="t1", test_id="T1", material_ids=[101], title="Quiz",
            num_questions=2, difficulty="easy",
        )
        with pytest.raises(ValueError, match="question-type mix"):
            await gen.generate(task)

    @pytest.mark.asyncio
    async def test_options_are_not_truncated_silently(self):
        """Обрезать варианты нельзя: `correct_index` после обрезки сьезжает."""
        rag = _make_rag_with_chunks([101])
        llm = _make_fake_llm([
            llm_response(1, 1, 0, multi_options=6),
            llm_response(1, 1, 0, multi_options=6),
        ])
        gen = TestGenerator(rag=rag, llm=llm)

        task = CreateTestTask(
            task_id="t1", test_id="T1", material_ids=[101], title="Quiz",
            num_questions=2, difficulty="easy",
        )
        with pytest.raises(ValueError):
            await gen.generate(task)
        # Ответ не «починен» — он не вышел наружу вовсе.
        assert len(llm.calls) == 3
