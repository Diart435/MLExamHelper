"""Тест отбора чанков для контекста теста.

Регрессия на баг: `get_chunks` брал первые N чанков документа, поэтому из
400-чанковой лекции в тест попадали только первые 120 — вторая половина
(другие главы) в тест не попадала **никогда**.
"""
import random
import uuid

import numpy as np
import pytest

from app.services.rag import RAGService
from app.services.vector_store import InMemoryVectorStore

MID = "mat-1"
CHUNK_COUNT = 400


class _StubEmbeddings:
    """Заглушка эмбеддингов: сервис не должен ходить в сеть."""

    async def embed(self, text: str):
        return [1.0, 0.0, 0.0]

    async def embed_batch(self, texts: list[str]):
        return [[1.0, 0.0, 0.0] for _ in texts]


class _StubLLM:
    """Заглушка LLM: конструктор настоящего клиента тянет env-прокси."""

    async def chat(self, prompt: str) -> str:
        return ""


class _StubReranker:
    async def rerank(self, question: str, candidates, top_k: int):
        return candidates[:top_k]


def _make_service() -> tuple[RAGService, InMemoryVectorStore]:
    store = InMemoryVectorStore()
    rag = RAGService(
        store=store,
        embeddings=_StubEmbeddings(),
        llm=_StubLLM(),
        reranker=_StubReranker(),
    )
    return rag, store


@pytest.mark.asyncio
async def test_context_covers_whole_document_not_only_prefix():
    rag, store = _make_service()
    for i in range(CHUNK_COUNT):
        await store.add(
            f"{MID}:{i:06d}",
            f"Факт номер {i}: содержательное утверждение о предмете.",
            np.array([1.0, 0.0, 0.0]),
            MID,
            ordinal=i,
        )

    per_material = await rag.context_for_materials([MID], max_chunks_total=120)
    assert len(per_material) == 1
    chunks = per_material[0][1]
    assert len(chunks) == 120

    texts = [c.text for c in chunks]
    # Первый и последний чанки документа присутствуют.
    assert "Факт номер 0:" in texts[0]
    assert "Факт номер 399:" in texts[-1]

    # Номера покрывают весь диапазон 0..399, а не только начало.
    numbers = sorted(int(t.split("Факт номер ")[1].split(":")[0]) for t in texts)
    assert numbers[0] == 0
    assert numbers[-1] == CHUNK_COUNT - 1
    # Разброс по всему документу: медиана — середина, а не начало.
    assert numbers[len(numbers) // 2] > 150


@pytest.mark.asyncio
async def test_context_labels_are_sequential_across_materials():
    rag, store = _make_service()
    for mid in ("m1", "m2"):
        for i in range(10):
            await store.add(
                f"{mid}:{i:06d}", f"Факт {mid}-{i}: текст.",
                np.array([1.0, 0.0]), mid, ordinal=i,
            )
    per_material = await rag.context_for_materials(["m1", "m2"], max_chunks_total=120)
    refs = [c.ref for _mid, chunks in per_material for c in chunks]
    assert refs == [f"C{i + 1}" for i in range(len(refs))]


@pytest.mark.asyncio
async def test_all_chunks_for_materials_returns_everything():
    rag, store = _make_service()
    for i in range(50):
        await store.add(
            f"{MID}:{i:06d}", f"Факт {i}: текст.",
            np.array([1.0, 0.0]), MID, ordinal=i,
        )
    per_material = await rag.all_chunks_for_materials([MID])
    assert len(per_material) == 1
    assert len(per_material[0][1]) == 50
    assert await rag.count_material_chunks([MID]) == 50


@pytest.mark.asyncio
async def test_context_default_limit_is_120():
    rag, store = _make_service()
    for i in range(200):
        await store.add(
            f"{MID}:{i:06d}", f"Факт {i}: текст.",
            np.array([1.0, 0.0]), MID, ordinal=i,
        )
    per_material = await rag.context_for_materials([MID])
    assert len(per_material[0][1]) == 120


class TestSelectChunksForMaterials:
    """Отбор N чанков из всех материалов — бюджет теста в чанках."""

    @staticmethod
    async def _fill(store, mid: str, count: int) -> None:
        for i in range(count):
            await store.add(
                f"{mid}:{i:06d}", f"Факт номер {i}: содержательное утверждение.",
                np.array([1.0, 0.0]), mid, ordinal=i,
            )

    @pytest.mark.asyncio
    async def test_takes_exactly_budget_of_chunks(self):
        rag, store = _make_service()
        await self._fill(store, MID, 400)
        out = await rag.select_chunks_for_materials([MID], 10, random.Random(1))
        assert len(out) == 1
        assert len(out[0][1]) == 10

    @pytest.mark.asyncio
    async def test_small_material_is_taken_whole(self):
        rag, store = _make_service()
        await self._fill(store, MID, 5)
        out = await rag.select_chunks_for_materials([MID], 30, random.Random(1))
        assert len(out[0][1]) == 5

    @pytest.mark.asyncio
    async def test_selection_covers_whole_document_not_prefix(self):
        """Главное: тест должен покрывать лекцию, а не её начало."""
        rag, store = _make_service()
        await self._fill(store, MID, 400)
        for seed in range(10):
            out = await rag.select_chunks_for_materials(
                [MID], 10, random.Random(seed)
            )
            numbers = sorted(
                int(c.text.split("Факт номер ")[1].split(":")[0]) for c in out[0][1]
            )
            assert numbers[0] < 100, f"seed={seed}: {numbers}"
            assert numbers[-1] > 300, f"seed={seed}: {numbers}"

    @pytest.mark.asyncio
    async def test_labels_are_sequential_over_selected_chunks(self):
        rag, store = _make_service()
        await self._fill(store, "m1", 50)
        await self._fill(store, "m2", 50)
        out = await rag.select_chunks_for_materials(
            ["m1", "m2"], 12, random.Random(1)
        )
        refs = [c.ref for _mid, chunks in out for c in chunks]
        assert refs == [f"C{i + 1}" for i in range(len(refs))]
        assert len(refs) == 12

    @pytest.mark.asyncio
    async def test_chunk_ids_are_normalized_uuids(self):
        rag, store = _make_service()
        await self._fill(store, MID, 10)
        out = await rag.select_chunks_for_materials([MID], 3, random.Random(1))
        for c in out[0][1]:
            uuid.UUID(c.chunk_id)

    @pytest.mark.asyncio
    async def test_different_seeds_give_different_selections(self):
        rag, store = _make_service()
        await self._fill(store, MID, 400)
        seen = set()
        for seed in range(8):
            out = await rag.select_chunks_for_materials(
                [MID], 10, random.Random(seed)
            )
            seen.add(tuple(c.ordinal for c in out[0][1]))
        assert len(seen) > 1, "разные сиды должны давать разные наборы"

    @pytest.mark.asyncio
    async def test_missing_material_is_skipped(self):
        rag, store = _make_service()
        await self._fill(store, MID, 20)
        out = await rag.select_chunks_for_materials(
            [MID, "нет-такого"], 5, random.Random(1)
        )
        assert [mid for mid, _ in out] == [MID]
