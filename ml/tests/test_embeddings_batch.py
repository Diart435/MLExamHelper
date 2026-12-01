"""Батчинг запросов к эмбеддингам: провайдер не принимает больше 300 000 токенов.

Регрессия на баг: книга на 444 страницы (1713 чанков = 574 191 токен) уходила
в провайдера одним запросом и падала с 400 BadRequest — материал не
индексировался вовсе. Теперь запрос режется на батчи, а эмбеддинги
возвращаются в порядке исходных текстов.
"""
import pytest

import app.services.embeddings as embeddings_module
from app.services.embeddings import (
    MAX_REQUEST_TOKENS,
    EmbeddingsClient,
    estimate_tokens,
    split_by_tokens,
)


class _FakeEmbedding:
    def __init__(self, index: int, embedding: list[float]):
        self.index = index
        self.embedding = embedding


class _FakeResponse:
    def __init__(self, data: list[_FakeEmbedding]):
        self.data = data


class _FakeEmbeddingsAPI:
    """Провайдер, который отвечает в обратном порядке — порядок не наш."""

    def __init__(self):
        self.calls: list[list[str]] = []

    async def create(self, model: str, input: list[str]):
        self.calls.append(list(input))
        data = [
            _FakeEmbedding(i, [float(len(text)), 1.0, 0.0])
            for i, text in enumerate(input)
        ]
        data.reverse()
        return _FakeResponse(data)


class _FakeClient:
    def __init__(self):
        self.embeddings = _FakeEmbeddingsAPI()


class _StubSettings:
    openrouter_api_key = "test-key"
    base_url = "http://localhost:9999/v1"
    embed_model = "test-embed"


@pytest.fixture
def client(monkeypatch) -> EmbeddingsClient:
    monkeypatch.setattr(embeddings_module, "get_settings", lambda: _StubSettings())
    client = EmbeddingsClient()
    client._client = _FakeClient()
    return client


def test_estimate_tokens_grows_with_length():
    assert estimate_tokens("") == 0
    assert estimate_tokens("a" * 228) == 100
    assert estimate_tokens("a" * 229) == 101


def test_split_by_tokens_respects_budget():
    texts = ["x" * 1000 for _ in range(10)]  # ~439 токенов каждый
    batches = split_by_tokens(texts, max_tokens=1000)
    assert len(batches) == 5
    for batch in batches:
        assert sum(estimate_tokens(t) for t in batch) <= 1000


def test_split_by_tokens_keeps_order_and_all_texts():
    texts = [f"текст {i}" for i in range(50)]
    batches = split_by_tokens(texts, max_tokens=20)
    assert [t for batch in batches for t in batch] == texts


def test_split_by_tokens_empty():
    assert split_by_tokens([]) == []


@pytest.mark.asyncio
async def test_embed_batch_splits_request_and_keeps_order(client, monkeypatch):
    monkeypatch.setattr(embeddings_module, "MAX_REQUEST_TOKENS", 1_000)
    texts = ["x" * 1000 for _ in range(10)]

    vectors = await client.embed_batch(texts)

    assert len(vectors) == 10
    # Провайдер отвечает в обратном порядке — эмбеддинги всё равно по входу.
    assert [v[0] for v in vectors] == [float(len(t)) for t in texts]
    # Запросов было больше одного: иначе провайдеру ушёл бы весь материал сразу.
    assert len(client._client.embeddings.calls) == 5
    for call in client._client.embeddings.calls:
        assert sum(estimate_tokens(t) for t in call) <= 1_000


@pytest.mark.asyncio
async def test_embed_batch_single_request_when_it_fits(client, monkeypatch):
    monkeypatch.setattr(embeddings_module, "MAX_REQUEST_TOKENS", 1_000_000)
    vectors = await client.embed_batch(["x" * 1000, "y" * 1000])
    assert len(vectors) == 2
    assert len(client._client.embeddings.calls) == 1


@pytest.mark.asyncio
async def test_embed_batch_empty(client):
    assert await client.embed_batch([]) == []
    assert client._client.embeddings.calls == []


@pytest.mark.asyncio
async def test_embed_batch_raises_when_provider_drops_vectors(client, monkeypatch):
    """Провайдер вернул меньше векторов, чем текстов — это ошибка, а не пустой ответ.

    Иначе эмбеддинги разъедутся по чанкам: вопрос будет привязан не к тому
    куску текста.
    """
    monkeypatch.setattr(embeddings_module, "MAX_REQUEST_TOKENS", 1_000_000)

    async def create(model: str, input: list[str]):
        return _FakeResponse([_FakeEmbedding(0, [0.0, 0.0, 0.0])])

    client._client.embeddings.create = create
    with pytest.raises(RuntimeError):
        await client.embed_batch(["a", "b"])


def test_max_request_tokens_below_provider_limit():
    """Потолок запроса — ниже лимита провайдера (300 000 токенов)."""
    assert MAX_REQUEST_TOKENS < 300_000
