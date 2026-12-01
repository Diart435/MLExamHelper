import math

from openai import AsyncOpenAI
from loguru import logger

from app.core.config import get_settings

# Сколько символов приходится на один токен. Замерено на реальном материале:
# книга на 444 страницы — 1.37 M символов = 574 191 токен, то есть ~2.28
# символа на токен (русский текст).
CHARS_PER_TOKEN = 2.28

# Потолок одного запроса к эмбеддингам. Провайдер (RouterAI) отвергает всё,
# что больше 300 000 токенов: книга на 444 страницы (1713 чанков =
# 574 191 токен) давала 400 BadRequest, и материал не индексировался вовсе.
# Держим 20 % запаса от потолка провайдера: оценка идёт по символам и может
# врать, а отказ стоит дороже лишнего запроса.
MAX_REQUEST_TOKENS = 240_000


def estimate_tokens(text: str) -> int:
    """Оценка числа токенов в тексте — по числу символов.

    epsilon в потолке: 228 / 2.28 в float даёт 100.00000000000001, и
    округление вверх давало бы 101 токен вместо 100.
    """
    return math.ceil(len(text) / CHARS_PER_TOKEN - 1e-9)


def split_by_tokens(
    texts: list[str], max_tokens: int | None = None
) -> list[list[str]]:
    """Разбить тексты на батчи, каждый не больше `max_tokens` токенов (оценка).

    Порядок сохраняется: батчи идут подряд, ничего не перемешивается и не
    теряется — эмбеддинги возвращаются в порядке исходных текстов.
    """
    limit = MAX_REQUEST_TOKENS if max_tokens is None else max_tokens
    batches: list[list[str]] = []
    current: list[str] = []
    current_tokens = 0
    for text in texts:
        tokens = estimate_tokens(text)
        if current and current_tokens + tokens > limit:
            batches.append(current)
            current = []
            current_tokens = 0
        current.append(text)
        current_tokens += tokens
    if current:
        batches.append(current)
    return batches


class EmbeddingsClient:
    def __init__(self) -> None:
        s = get_settings()
        # Имя поля `openrouter_api_key` историческое (провайдер теперь RouterAI) —
        # переименование вне задачи, на него завязаны compose и CI.
        self._client = AsyncOpenAI(api_key=s.openrouter_api_key, base_url=s.base_url)
        self._model = s.embed_model

    async def embed(self, text: str) -> list[float]:
        resp = await self._client.embeddings.create(model=self._model, input=text)
        return resp.data[0].embedding

    async def embed_batch(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        vectors: list[list[float]] = []
        for batch in split_by_tokens(texts):
            resp = await self._client.embeddings.create(model=self._model, input=batch)
            # Провайдер не обязан возвращать векторы в порядке запроса —
            # `index` в ответе единственный надёжный признак позиции.
            ordered = sorted(resp.data, key=lambda d: getattr(d, "index", 0))
            if len(ordered) != len(batch):
                raise RuntimeError(
                    f"Embeddings provider returned {len(ordered)} vectors "
                    f"for {len(batch)} texts"
                )
            vectors.extend(d.embedding for d in ordered)
            logger.info(f"Embedded {len(batch)} texts via {self._model}")
        return vectors
