"""Vector stores for RAG.

Two backends with the same interface:

  - InMemoryVectorStore: numpy, теряется при рестарте. Для тестов и dev
    без Docker.
  - PgVectorStore: asyncpg + Postgres+pgvector, persistent, переживает
    рестарт worker'а. Пишет в таблицу `material_chunks`, которую создаёт
    backend (миграция `001-initial-schema.sql`).

Factory `create_vector_store(settings)` выбирает backend по env
`VECTOR_STORE_BACKEND` (mem | pg). RAGService получает store через DI,
поэтому оба варианта прозрачны для handler'ов и demo.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Protocol

import numpy as np
from loguru import logger

from app.core.config import Settings, get_settings
from app.core.db import install_json_codecs
from app.services.test_size import MaterialVolume


def _normalize(v: np.ndarray) -> np.ndarray:
    norm = np.linalg.norm(v)
    return v / norm if norm > 0 else v


def _cosine_similarity(a: np.ndarray, b: np.ndarray) -> float:
    """Both vectors must be 1-D. Returns float in [-1, 1]."""
    na, nb = _normalize(a), _normalize(b)
    return float(np.dot(na, nb))


@dataclass
class Hit:
    chunk_id: str
    text: str
    score: float
    # Структура документа. `page_number` — номер страницы в исходном файле
    # (None, если формат без страниц), `heading` — заголовок раздела, под
    # которым лежит чанк, `ordinal` — порядковый номер чанка в документе.
    # Поля необязательные, чтобы старый код не сломался.
    page_number: int | None = None
    heading: str | None = None
    ordinal: int = 0


class VectorStore(Protocol):
    """Контракт, который использует RAGService. Реализуют оба backend'а."""

    async def add(
        self, chunk_id: str, text: str, vector: np.ndarray, material_id: str,
        *, page_number: int | None = None, heading: str | None = None,
        ordinal: int = 0,
    ) -> None: ...
    async def search(
        self, query_vector: np.ndarray, top_k: int = 4,
        material_id: str | None = None,
    ) -> list[Hit]: ...
    async def get_chunks(
        self, material_id: str, limit: int | None = None,
    ) -> list[Hit]: ...
    async def get_chunk_count(self, material_id: str) -> int: ...
    async def get_material_volume(self, material_id: str) -> MaterialVolume: ...
    async def has_material(self, material_id: str) -> bool: ...
    async def materials_indexed(self) -> set[str]: ...
    def __len__(self) -> int: ...


# ============================================================================
#  In-memory
# ============================================================================

class InMemoryVectorStore:
    """Simple in-memory vector store. Not persistent — one process lifetime.

    Chunks are grouped by material_id, and search() filters by material_id
    so chunks from other materials never leak into the answer.

    NOTE: методы async, чтобы сигнатура совпадала с PgVectorStore. Для
    in-memory оверхед миллисекундный (микротаски), зато RAGService
    использует один await-путь для обоих backend'ов.
    """

    def __init__(self) -> None:
        # chunk_id -> (text, vector, material_id, page_number, heading, ordinal)
        self._chunks: dict[str, tuple[str, np.ndarray, str, int | None, str | None, int]] = {}

    async def add(
        self, chunk_id: str, text: str, vector: np.ndarray, material_id: str,
        *, page_number: int | None = None, heading: str | None = None,
        ordinal: int = 0,
    ) -> None:
        self._chunks[chunk_id] = (text, vector, material_id, page_number, heading, ordinal)

    def _entry(self, chunk_id: str) -> tuple[str, np.ndarray, str, int | None, str | None, int]:
        """Развернуть запись чанка, терпимо к старому формату.

        Раньше запись была тройкой (text, vector, material_id). Тесты и
        внешний код могут класть в `_chunks` напрямую — не пусть это падает
        с «not enough values to unpack».
        """
        raw = self._chunks[chunk_id]
        if len(raw) == 3:
            text, vec, mid = raw
            return (text, vec, mid, None, None, 0)
        return raw

    def __len__(self) -> int:
        return len(self._chunks)

    async def materials_indexed(self) -> set[str]:
        return {m for m in self._materials()}

    def _materials(self) -> list[str]:
        return [self._entry(cid)[2] for cid in self._chunks]

    async def has_material(self, material_id: str) -> bool:
        return any(m == material_id for m in self._materials())

    async def search(self, query_vector: np.ndarray, top_k: int = 4, material_id: str | None = None) -> list[Hit]:
        items = []
        for cid in self._chunks:
            txt, vec, mid, page, head, ordn = self._entry(cid)
            if material_id is None or mid == material_id:
                items.append((cid, txt, vec, page, head, ordn))
        if not items:
            return []
        scores = [_cosine_similarity(query_vector, vec) for (_c, _t, vec, _p, _h, _o) in items]
        order = np.argsort(scores)[::-1][:top_k]
        return [
            Hit(
                chunk_id=items[i][0], text=items[i][1], score=float(scores[i]),
                page_number=items[i][3], heading=items[i][4], ordinal=items[i][5],
            )
            for i in order
        ]

    async def get_chunks(self, material_id: str, limit: int | None = None) -> list[Hit]:
        """Вернуть чанки материала **в порядке документа** (по `ordinal`).

        Раньше сортировка была по `chunk_id`, а chunk_id — это UUID5 от строки
        «<material_id>:<случайный hex>»: такой tie-break сортирует по хэшу, а
        не по документу. Теперь порядок задаёт `ordinal` — сквозной номер
        чанка в материале.

        Для test generation не нужен similarity-based retrieval — нужно скормить
        модели как можно больше исходного материала. Score ставим 0.0
        (не similarity).
        """
        items = []
        for cid in self._chunks:
            txt, _vec, mid, page, head, ordn = self._entry(cid)
            if mid == material_id:
                items.append((cid, txt, page, head, ordn))
        # Порядок — по `ordinal` (номер чанка в документе). При равном
        # `ordinal` (записи, положиленные напрямую в `_chunks`, без
        # ordinal) детерминированный tie-break по chunk_id.
        items.sort(key=lambda x: (x[4], x[0]))
        if limit is not None:
            items = items[:limit]
        return [
            Hit(
                chunk_id=cid, text=txt, score=0.0,
                page_number=page, heading=head, ordinal=ordn,
            )
            for cid, txt, page, head, ordn in items
        ]

    async def get_chunk_count(self, material_id: str) -> int:
        """Сколько чанков у материала — нужно, чтобы решить, влезает ли он
        в контекст целиком."""
        return sum(1 for m in self._materials() if m == material_id)

    async def get_material_volume(self, material_id: str) -> MaterialVolume:
        """Объём материала: страницы, чанки и символы.

        Размер теста — функция объёма материала, а не оценки модели, поэтому
        хранилище должно отдавать объём детерминированно (см.
        `app/services/test_size.py`).

        Номера страниц есть не у всех форматов: если ни у одного чанка их
        нет, `pages` остаётся None, и объём оценивается по символам.
        """
        chunks = 0
        chars = 0
        pages: list[int] = []
        for cid in self._chunks:
            text, _vec, mid, page, _head, _ordn = self._entry(cid)
            if mid != material_id:
                continue
            chunks += 1
            chars += len(text)
            if page is not None:
                pages.append(int(page))
        return MaterialVolume(
            pages=max(pages) if pages else None,
            chunks=chunks,
            chars=chars,
        )


# ============================================================================
#  Postgres + pgvector
# ============================================================================

class PgVectorStore:
    """Persistent vector store on Postgres + pgvector.

    Connection — пул asyncpg. Embedding-колонка vector(1536). Cosine-distance
    считается в БД через оператор `<=>` (`vector_cosine_ops`).

    Схема — та, что заливает backend (миграция `001-initial-schema.sql`):
    таблица `material_chunks` (chunk_id UUID PK, material_id UUID FK→materials,
    text_chunk, embedding vector(1536)). Идентификатор чанка приходит от
    RAGService строкой вида "<material_id>:<hex>" — в БД он лежит UUID,
    поэтому детерминированно отображаем строку в UUID5: re-ingest того же
    материала перезапишет те же чанки, а не заведёт дубли.

    `material_id` в базе — UUID, его создаёт backend (строка `materials`).
    Поэтому читаем через `material_id::text = $1`: не-UUID идентификатор
    даёт «не найдено», а не ошибку приведения типа.
    """

    def __init__(self, dsn: str, pool_min_size: int = 1, pool_max_size: int = 4) -> None:
        self._dsn = dsn
        self._pool_min_size = pool_min_size
        self._pool_max_size = pool_max_size
        self._pool = None  # создаётся в connect()

    async def connect(self) -> None:
        if self._pool is not None:
            return
        import asyncpg  # локальный импорт — pytest с backend=mem не тянет драйвер
        self._pool = await asyncpg.create_pool(
            self._dsn, min_size=self._pool_min_size, max_size=self._pool_max_size,
            init=install_json_codecs,
        )
        logger.info(f"PgVectorStore connected (min={self._pool_min_size}, "
                    f"max={self._pool_max_size})")

    async def close(self) -> None:
        if self._pool is not None:
            await self._pool.close()
            self._pool = None

    async def __aenter__(self) -> "PgVectorStore":
        await self.connect()
        return self

    async def __aexit__(self, *exc) -> None:
        await self.close()

    # ---- запись ---------------------------------------------------------

    async def add(
        self, chunk_id: str, text: str, vector: np.ndarray, material_id: str,
        *, page_number: int | None = None, heading: str | None = None,
        ordinal: int = 0,
    ) -> None:
        """Записать чанк в `material_chunks`.

        `created_at` задаётся явно: `now() + (ordinal * 1 мс)`. Колонка уже
        есть (`NOT NULL DEFAULT CURRENT_TIMESTAMP`), а явное значение
        перекрывает дефолт — так порядок документа сохраняется в БД без
        миграции. Иначе все чанки одного батча получили бы одинаковый
        `created_at`, и порядок определялся бы случайным `chunk_id`.
        """
        await self.connect()
        emb = _to_pg_vector(vector)
        # Колонка `heading` — VARCHAR(255): длинный заголовок уронил бы всю
        # запись («value too long for type character varying(255)»).
        head = heading[:255] if heading else None
        async with self._pool.acquire() as conn:
            await conn.execute(
                """
                INSERT INTO material_chunks
                    (chunk_id, material_id, text_chunk, embedding,
                     page_number, heading, created_at)
                VALUES ($1, $2, $3, $4::vector, $5, $6,
                        now() + ($7::int * interval '1 millisecond'))
                ON CONFLICT (chunk_id) DO UPDATE
                  SET text_chunk = EXCLUDED.text_chunk,
                      embedding = EXCLUDED.embedding,
                      page_number = EXCLUDED.page_number,
                      heading = EXCLUDED.heading
                """,
                _uuid5(chunk_id), _as_uuid(material_id), text, emb,
                page_number, head, int(ordinal),
            )

    # ---- чтение ---------------------------------------------------------

    async def has_material(self, material_id: str) -> bool:
        await self.connect()
        async with self._pool.acquire() as conn:
            row = await conn.fetchrow(
                "SELECT 1 FROM material_chunks WHERE material_id::text = $1 LIMIT 1",
                material_id,
            )
            return row is not None

    async def materials_indexed(self) -> set[str]:
        await self.connect()
        async with self._pool.acquire() as conn:
            rows = await conn.fetch(
                "SELECT DISTINCT material_id::text AS mid FROM material_chunks"
            )
            return {r["mid"] for r in rows}

    async def search(
        self, query_vector: np.ndarray, top_k: int = 4,
        material_id: str | None = None,
    ) -> list[Hit]:
        await self.connect()
        emb = _to_pg_vector(query_vector)
        # pgvector возвращает distance (cosine distance ∈ [0, 2]); нашему
        # контракту нужна similarity ∈ [-1, 1], конвертируем как 1 - distance.
        sql = """
            SELECT chunk_id, text_chunk, page_number, heading,
                   (1 - (embedding <=> $1::vector)) AS score
            FROM material_chunks
            WHERE material_id::text = $2
            ORDER BY embedding <=> $1::vector
            LIMIT $3
        """
        async with self._pool.acquire() as conn:
            rows = await conn.fetch(sql, emb, material_id, top_k)
        return [
            Hit(
                chunk_id=str(r["chunk_id"]), text=r["text_chunk"], score=float(r["score"]),
                page_number=r["page_number"], heading=r["heading"],
            )
            for r in rows
        ]

    async def get_chunks(
        self, material_id: str, limit: int | None = None,
    ) -> list[Hit]:
        """Чанки материала в порядке документа. Для test generation.

        Порядок — по `created_at` (в него пишется `now() + ordinal мс`, то
        есть порядок документа), внутри одного батча `chunk_id` как
        вторичный ключ: детерминированный порядок вместо произвольного.
        `ordinal` проставляется по индексу в выдаче (с 0).
        """
        await self.connect()
        sql = (
            "SELECT chunk_id, text_chunk, page_number, heading FROM material_chunks "
            "WHERE material_id::text = $1 ORDER BY created_at, chunk_id"
        )
        args: list = [material_id]
        if limit is not None:
            sql += " LIMIT $2"
            args.append(int(limit))
        async with self._pool.acquire() as conn:
            rows = await conn.fetch(sql, *args)
        return [
            Hit(
                chunk_id=str(r["chunk_id"]), text=r["text_chunk"], score=0.0,
                page_number=r["page_number"], heading=r["heading"], ordinal=i,
            )
            for i, r in enumerate(rows)
        ]

    async def get_chunk_count(self, material_id: str) -> int:
        """Сколько чанков у материала."""
        await self.connect()
        async with self._pool.acquire() as conn:
            n = await conn.fetchval(
                "SELECT COUNT(*) FROM material_chunks WHERE material_id::text = $1",
                material_id,
            )
        return int(n or 0)

    async def get_material_volume(self, material_id: str) -> MaterialVolume:
        """Объём материала: страницы, чанки и символы.

        `MAX(page_number)` — ТОЧНОЕ число страниц PDF: номера страниц в
        `material_chunks` проставлены чанкером при разборе исходника, и
        максимум по ним совпадает с реальным числом страниц документа.

        Если номеров страниц нет ни у одного чанка (формат без страниц),
        `MAX` вернёт NULL — `pages` останется None, и объём оценится по
        символам.
        """
        await self.connect()
        async with self._pool.acquire() as conn:
            row = await conn.fetchrow(
                """
                SELECT MAX(page_number) AS pages,
                       COUNT(*) AS chunks,
                       COALESCE(SUM(length(text_chunk)), 0) AS chars
                FROM material_chunks
                WHERE material_id::text = $1
                """,
                material_id,
            )
        pages = row["pages"]
        # asyncpg отдаёт COUNT/SUM как int/Decimal — приводим к int, иначе
        # дальше по объёму арифметика поедет.
        return MaterialVolume(
            pages=int(pages) if pages is not None else None,
            chunks=int(row["chunks"] or 0),
            chars=int(row["chars"] or 0),
        )

    async def __len__(self) -> int:
        await self.connect()
        async with self._pool.acquire() as conn:
            row = await conn.fetchrow("SELECT COUNT(*) AS n FROM material_chunks")
        return int(row["n"])


def _to_pg_vector(v: np.ndarray) -> str:
    """numpy → строковое представление 'v1,v2,...,vn' для cast $X::vector."""
    arr = np.asarray(v, dtype=np.float32).ravel()
    return "[" + ",".join(f"{x:.7f}" for x in arr) + "]"


def _uuid5(chunk_id: str) -> uuid.UUID:
    """Строка "<material_id>:<hex>" → детерминированный UUID.

    Колонка chunk_id в БД — UUID. UUID5 даёт стабильный маппинг: повторный
    ingest того же материала перезапишет те же строки, а не заведёт дубли.
    """
    return uuid.uuid5(uuid.NAMESPACE_URL, chunk_id)


def normalize_chunk_id(raw: str) -> str:
    """chunk_id из vector store → UUID-строка для `test_questions.source_chunk_id`.

    PgVectorStore отдаёт настоящий UUID из `material_chunks` — возвращаем его
    как есть. InMemoryVectorStore отдаёт сырой ключ "<material_id>:<hex>" —
    приводим тем же UUID5, что используется при записи в Postgres, чтобы
    идентификатор был корректным UUID в обоих режимах.
    """
    try:
        return str(uuid.UUID(str(raw)))
    except (ValueError, AttributeError, TypeError):
        return str(_uuid5(str(raw)))


def _as_uuid(material_id: str) -> uuid.UUID:
    """material_id → UUID. В БД material_id — UUID, его создаёт backend."""
    try:
        return uuid.UUID(str(material_id))
    except (ValueError, AttributeError, TypeError) as e:
        raise ValueError(
            f"material_id must be a UUID (backend creates the 'materials' row): {material_id!r}"
        ) from e


# ============================================================================
#  Factory
# ============================================================================

def create_vector_store(settings: Settings | None = None) -> VectorStore:
    """Выбирает backend по `VECTOR_STORE_BACKEND`. Sync — оба конструктора
    лёгкие; PgVectorStore.connect() отложен до первого await."""
    s = settings or get_settings()
    backend = (s.vector_store_backend or "mem").lower()
    if backend == "pg":
        logger.info("Vector store backend: pgvector (Postgres)")
        return PgVectorStore(s.database_url)
    if backend == "mem":
        logger.info("Vector store backend: in-memory (lost on restart)")
        return InMemoryVectorStore()
    raise ValueError(
        f"Unknown VECTOR_STORE_BACKEND={backend!r} (expected 'mem' or 'pg')"
    )
