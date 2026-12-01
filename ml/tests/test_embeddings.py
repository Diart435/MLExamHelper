"""Эмбеддинги пачкой: один запрос, порядок векторов — по входу.

Регрессия на баг: книга на 444 страницы (1713 чанков = 574 191 токен) уходила
в провайдера одним запросом и падала с 400 BadRequest — материал не
индексировался вовсе. Размер материала теперь ограничен заранее
(`rag.MAX_INDEX_TOKENS`), чтобы он в один запрос помещался.
"""
import pytest

import app.services.embeddings as embeddings_module
from app.services.embeddings import EmbeddingsClient, estimate_tokens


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


@pytest.mark.asyncio
async def test_embed_batch_sends_one_request(client):
    texts = ["x" * 1000 for _ in range(10)]
    vectors = await client.embed_batch(texts)

    assert len(vectors) == 10
    # Один запрос: материал уходит провайдеру целиком, без разбиения.
    assert len(client._client.embeddings.calls) == 1
    assert client._client.embeddings.calls[0] == texts


@pytest.mark.asyncio
async def test_embed_batch_keeps_input_order(client):
    """Провайдер отвечает в обратном порядке — эмбеддинги всё равно по входу.

    Иначе вопрос привяжется не к тому куску текста.
    """
    texts = [f"текст {i}" for i in range(5)]
    vectors = await client.embed_batch(texts)
    assert [v[0] for v in vectors] == [float(len(t)) for t in texts]


@pytest.mark.asyncio
async def test_embed_batch_empty(client):
    assert await client.embed_batch([]) == []
    assert client._client.embeddings.calls == []


@pytest.mark.asyncio
async def test_embed_batch_raises_when_provider_drops_vectors(client):
    """Провайдер вернул меньше векторов, чем текстов — это ошибка, а не пустой ответ.

    Иначе эмбеддинги разъедутся по чанкам: вопрос будет привязан не к тому
    куску текста.
    """

    async def create(model: str, input: list[str]):
        return _FakeResponse([_FakeEmbedding(0, [0.0, 0.0, 0.0])])

    client._client.embeddings.create = create
    with pytest.raises(RuntimeError):
        await client.embed_batch(["a", "b"])
