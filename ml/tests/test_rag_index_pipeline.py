"""Тесты индексации материала: чистка мусора, страницы, заголовки, потолок.

Регрессии на баги:
  - служебные строки (шапка министерства, оглавление, номера страниц)
    попадали в pgvector, и модель строила по ним вопросы;
  - страницы склеивались, номер страницы терялся;
  - повторный ingest множил дубли (id был случайным);
  - материал больше потолка индексации уходил в провайдера одним запросом
    и падал с 400 (книга на 444 страницы: 574 191 токен при лимите 300 000).
"""
import numpy as np
import pytest

import app.services.rag as rag_module
from app.services.chunker import PAGE_BREAK
from app.services.embeddings import estimate_tokens
from app.services.rag import RAGService
from app.services.vector_store import InMemoryVectorStore

MID = "mat-1"
MID2 = "mat-2"


class _StubEmbeddings:
    async def embed(self, text: str):
        return [1.0, 0.0, 0.0]

    async def embed_batch(self, texts: list[str]):
        return [[1.0, 0.0, 0.0] for _ in texts]


class _StubLLM:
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


def _body(text: str, times: int = 6) -> str:
    return (text + " ") * times


NOISE = (
    "МИНИСТЕРСТВО НАУКИ И ВЫСШЕГО ОБРАЗОВАНИЯ РОССИЙСКОЙ ФЕДЕРАЦИИ\n"
    "УТВЕРЖДАЮ\n"
    "====\n"
    "----\n"
    "12\n"
    "Стр 5\n"
    "Введение …… 7\n"
    "(1 row)\n"
    "Тел: +7 495 000-00-00\n"
    "E-mail: info@example.com\n"
    "http://example.com\n"
)


@pytest.mark.asyncio
async def test_service_lines_do_not_reach_the_store():
    rag, store = _make_service()
    content = _body(
        "Определитель матрицы — это число, которое вычисляется по формуле "
        "Лейкса через миноры соответствующего порядка"
    )
    n = await rag.index_material(MID, NOISE + content)
    assert n == 1

    hits = await store.get_chunks(MID)
    assert len(hits) == 1
    text = hits[0].text
    assert "МИНИСТЕРСТВО" not in text
    assert "УТВЕРЖДАЮ" not in text
    assert "====" not in text
    assert "Стр 5" not in text
    assert "(1 row)" not in text
    assert "info@example.com" not in text
    assert "Определитель матрицы" in text


@pytest.mark.asyncio
async def test_pure_noise_material_produces_no_chunks():
    rag, store = _make_service()
    assert await rag.index_material(MID, NOISE) == 0
    assert await store.get_chunk_count(MID) == 0


@pytest.mark.asyncio
async def test_page_numbers_and_headings_are_recorded():
    rag, store = _make_service()
    body1 = _body(
        "Определитель матрицы — это число, которое вычисляется по формуле "
        "Лейкса через миноры соответствующего порядка",
        times=8,
    )
    body2 = _body(
        "Векторное пространство — это множество элементов, в котором заданы "
        "операции сложения и умножения на скаляр",
        times=16,
    )
    doc = (
        f"ГЛАВА 1. МАТРИЦЫ\n{body1}\n"
        f"{PAGE_BREAK}\n"
        f"ГЛАВА 2. ВЕКТОРЫ\n{body2}\n"
    )
    assert await rag.index_material(MID, doc) >= 2

    hits = await store.get_chunks(MID)
    pages = [h.page_number for h in hits]
    assert 1 in pages
    assert 2 in pages
    # Страницы идут по возрастанию — значит порядок документа сохранён.
    assert pages == sorted(pages)
    headings = {h.heading for h in hits if h.heading}
    assert any("ГЛАВА 1" in h for h in headings)
    assert any("ГЛАВА 2" in h for h in headings)


@pytest.mark.asyncio
async def test_document_without_page_break_has_unknown_page():
    rag, store = _make_service()
    doc = "ГЛАВА 1. МАТРИЦЫ\n" + _body(
        "Определитель матрицы — это число, которое вычисляется по формуле Лейкса",
        times=8,
    )
    await rag.index_material(MID, doc)
    hits = await store.get_chunks(MID)
    assert hits
    # Для не-PDF форматов номер страницы неизвестен — честнее None, чем 1.
    assert all(h.page_number is None for h in hits)


@pytest.mark.asyncio
async def test_reindex_does_not_duplicate_chunks():
    rag, store = _make_service()
    doc = "ГЛАВА 1. МАТРИЦЫ\n" + _body(
        "Определитель матрицы — это число, которое вычисляется по формуле Лейкса",
        times=8,
    )
    first = await rag.index_material(MID, doc)
    second = await rag.index_material(MID, doc)
    assert first == second
    assert await store.get_chunk_count(MID) == first


@pytest.mark.asyncio
async def test_chunk_ids_are_deterministic():
    rag, store = _make_service()
    doc = "ГЛАВА 1. МАТРИЦЫ\n" + _body(
        "Определитель матрицы — это число, которое вычисляется по формуле Лейкса",
        times=8,
    )
    await rag.index_material(MID, doc)
    ids = [h.chunk_id for h in await store.get_chunks(MID)]
    assert ids == [f"{MID}:{i:06d}" for i in range(len(ids))]


@pytest.mark.asyncio
async def test_oversized_document_is_indexed_partially(monkeypatch):
    """Материал больше потолка индексируется частично — по началу документа.

    Зачем: провайдер эмбеддингов принимает не больше 300 000 токенов на запрос,
    а книга на 444 страницы даёт 1713 чанков = 574 191 токен и падает с 400.
    Обрезаем по бюджету токенов; хвост документа не индексируется вовсе.
    """
    rag, store = _make_service()
    paragraphs = [
        f"Параграф {i}. Обсуждается понятие матрицы {i} и вектора {i}."
        for i in range(40)
    ]
    doc = "ГЛАВА 1. МАТРИЦЫ\n" + "\n".join(p * 3 for p in paragraphs)

    # сколько чанков в материале без потолка
    monkeypatch.setattr(rag_module, "MAX_INDEX_TOKENS", 10_000_000)
    total = await rag.index_material(MID, doc)
    assert total > 3

    monkeypatch.setattr(rag_module, "MAX_INDEX_TOKENS", 2_000)
    n = await rag.index_material(MID2, doc)

    assert 0 < n < total
    hits = await store.get_chunks(MID2)
    assert len(hits) == n
    # Осталось начало документа — порядок не нарушен.
    assert "Параграф 0" in hits[0].text
    assert [h.chunk_id for h in hits] == [f"{MID2}:{i:06d}" for i in range(n)]
    # Бюджет токенов выдержан.
    assert sum(estimate_tokens(h.text) for h in hits) <= 2_000


@pytest.mark.asyncio
async def test_tiny_budget_still_keeps_first_chunk(monkeypatch):
    """Потолок меньше одного чанка — чанк всё равно один.

    Иначе материал остался бы пустым, и вопросы по нему создать нельзя.
    """
    monkeypatch.setattr(rag_module, "MAX_INDEX_TOKENS", 1)
    rag, store = _make_service()
    doc = "ГЛАВА 1. МАТРИЦЫ\n" + _body(
        "Определитель матрицы — это число, которое вычисляется по формуле Лейкса",
        times=8,
    )
    assert await rag.index_material(MID, doc) == 1
    assert await store.get_chunk_count(MID) == 1


@pytest.mark.asyncio
async def test_document_within_limit_is_indexed_fully(monkeypatch):
    """Материал в пределах потолка индексируется целиком — обрезания нет."""
    monkeypatch.setattr(rag_module, "MAX_INDEX_TOKENS", 10_000_000)
    rag, store = _make_service()
    doc = "ГЛАВА 1. МАТРИЦЫ\n" + _body(
        "Определитель матрицы — это число, которое вычисляется по формуле Лейкса",
        times=8,
    )
    assert await rag.index_material(MID, doc) == 1
    assert await store.get_chunk_count(MID) == 1
