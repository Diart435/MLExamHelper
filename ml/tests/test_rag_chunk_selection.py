"""Тест отбора чанков для контекста теста.

Регрессия на баг: `get_chunks` брал первые N чанков документа, поэтому из
400-чанковой лекции в тест попадали только первые 120 — вторая половина
(другие главы) в тест не попадала **никогда**.
"""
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
