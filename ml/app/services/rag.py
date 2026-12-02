from dataclasses import dataclass
import random

import numpy as np
from loguru import logger

from app.services import chunk_filter
from app.services.chunk_selection import select_chunk_indices
from app.services.chunker import PAGE_BREAK, detect_heading, split_text_with_spans
from app.services.embeddings import EmbeddingsClient, estimate_tokens
from app.services.llm import LLMClient
from app.services.reranker import Reranker
from app.services.test_size import MaterialVolume
from app.services.vector_store import (
    Hit,
    InMemoryVectorStore,
    VectorStore,
    create_vector_store,
    normalize_chunk_id,
)

# Потолок индексации: сколько токенов одного материала попадает в индекс.
#
# Зачем: провайдер эмбеддингов принимает не больше 300 000 токенов на запрос,
# и материал уходит ему ОДНИМ запросом. Книга на 444 страницы даёт 1713
# чанков = 574 191 токен -> 400 BadRequest, материал не индексировался вовсе.
#
# Потолок ниже лимита провайдера на 17 %: токены считаются по символам
# (2.28 символа на токен), и на плотном тексте оценка может врать вверх.
# 250 000 токенов — это 747 чанков книги, то есть страницы 1-188 из 444.
#
# Что происходит с хвостом: он НЕ индексируется. Материал помечается
# готовым, но вопросы могут прийти только из начала документа. Это
# осознанный размен: дешёвый и предсказуемый ingest на книгах в 444 страницы
# вместо отказа. Покрытие по исходнику видно только по логу индексации —
# отдельного флага в схеме БД нет.
MAX_INDEX_TOKENS = 250_000


@dataclass
class RAGAnswer:
    answer: str
    sources: list[Hit]


@dataclass
class ChunkRef:
    """Чанк материала в контексте генерации теста.

    `ref` — короткая метка («C7»), которую LLM копирует в `source_chunk_ref`;
    `chunk_id` — настоящий идентификатор чанка (UUID из `material_chunks`),
    который backend запишет в `test_questions.source_chunk_id`.

    Метка нужна потому, что модель не выдумывает UUID: в JSON Schema метка
    задаётся enum'ом реальных меток, поэтому вопрос не может сослаться на
    несуществующий чанк.

    `page_number` и `heading` — структура документа (страница и раздел),
    нужна для привязки вопроса к источнику. Значения по умолчанию оставлены
    для совместимости с прежними позиционными конструкторами.
    """

    __test__ = False  # не pytest-класс
    ref: str
    chunk_id: str
    text: str
    page_number: int | None = None
    heading: str | None = None
    ordinal: int = 0


class RAGService:
    """Index materials and answer questions grounded in them.

    No knowledge of Redis, MinIO, HTTP, or any transport. Demo and worker
    both instantiate this class and call its methods.

    Vector store backend (in-memory vs pgvector) выбирается в `__init__` через
    `create_vector_store()` либо пробрасывается явно (для тестов).
    """

    NO_INFO_ANSWER = "В документах не нашёл информации."

    def __init__(
        self,
        embeddings: EmbeddingsClient | None = None,
        llm: LLMClient | None = None,
        reranker: Reranker | None = None,
        store: VectorStore | None = None,
        chunk_size: int = 800,
        chunk_overlap: int = 100,
    ) -> None:
        # NB: используем `is not None`, а не `store or ...`. VectorStore
        # определяет __len__, и пустой InMemoryVectorStore делает `bool(store)
        # == False` — `or` тогда отбросил бы его и подсунул create_vector_store().
        self.embeddings = embeddings if embeddings is not None else EmbeddingsClient()
        self.llm = llm if llm is not None else LLMClient()
        self.reranker = reranker if reranker is not None else Reranker(llm=self.llm)
        self._store: VectorStore = store if store is not None else create_vector_store()
        self.chunk_size = chunk_size
        self.chunk_overlap = chunk_overlap

    # ---- индексация -----------------------------------------------------

    @staticmethod
    def _split_pages(text: str) -> tuple[str, list[tuple[int, int, int]]]:
        """Разделить текст на страницы по маркеру `PAGE_BREAK`.

        Возвращает (текст без маркеров, список диапазонов (start, end,
        page_number)). Если маркеров нет — единственная страница с
        `page_number = None`: для не-PDF форматов номер страницы неизвестен,
        и `None` честнее, чем выдуманная «1».
        """
        if PAGE_BREAK not in text:
            return text, [(0, len(text), None)]

        pages: list[str] = []
        parts = text.split(PAGE_BREAK)
        for part in parts:
            # Разделитель `\n\f\n` — три символа; сам маркер — один.
            # Отрезаем окружающие переводы строк, они не содержат текста.
            pages.append(part.strip("\n"))
        joined = "\n\n".join(pages)
        # Смещения считаем по уже склеенному тексту: иначе они разъедутся
        # с `joined` (страницы склеиваются разделителем длиной 2, а в
        # исходнике между ними было три символа) и номер страницы уедет.
        ranges: list[tuple[int, int, int]] = []
        pos = 0
        for i, page in enumerate(pages):
            start = pos
            end = pos + len(page)
            ranges.append((start, end, i + 1))
            pos = end + 2  # длина разделителя между страницами
        return joined, ranges

    @staticmethod
    def _page_for_offset(ranges: list[tuple[int, int, int]], offset: int) -> int | None:
        """Страница, в диапазон которой попал offset."""
        for start, end, page in ranges:
            if start <= offset < end:
                return page
        return None

    @staticmethod
    def _heading_before(text: str, offset: int, window: int = 10) -> str | None:
        """Заголовок раздела перед началом чанка.

        Берём последние ~10 непустых строк текста до смещения и ищем среди
        них последнюю строку-заголовок.
        """
        prefix = text[:offset]
        lines = [ln for ln in prefix.split("\n") if ln.strip()]
        return detect_heading(lines[-window:])

    @staticmethod
    def _truncate_to_budget(
        kept: list[tuple[str, int | None, str | None]],
    ) -> list[tuple[str, int | None, str | None]]:
        """Обрезать материал по бюджету токенов — остаётся начало документа.

        Первый чанк остаётся всегда: иначе материал не индексируется вовсе, и
        вопросы по нему создать нельзя.
        """
        tokens = 0
        for i, (text, _page, _heading) in enumerate(kept):
            chunk_tokens = estimate_tokens(text)
            if i > 0 and tokens + chunk_tokens > MAX_INDEX_TOKENS:
                return kept[:i]
            tokens += chunk_tokens
        return kept

    async def index_material(self, material_id: str | int, text: str) -> int:
        """Нарезать, почистить, эмбеддингировать и сохранить материал.

        Возвращает число **полезных** чанков (без мусора и дублей).

        Порядок шагов важен:
          1. страницы восстанавливаются по маркеру `PAGE_BREAK` — без этого
             номера страниц в БД не будет;
          2. текст режется на чанки со смещениями (`split_text_with_spans`);
          3. каждый чанк чистится от служебных строк; мусор и дубли
             (следствие `overlap`) выбрасываются;
          4. эмбеддинги считаются **только по оставшимся** чанкам — не
             тратим запросы на мусор;
          5. материал больше `MAX_INDEX_TOKENS` токенов обрезается по
             началу документа — иначе провайдер эмбеддингов отвергает
             запрос (лимит 300 000 токенов на запрос);
          6. `chunk_id` детерминированный (`<material_id>:<ordinal>`), поэтому
             повторный ingest перезапишет те же строки, а не заведёт дубли.
        """
        mid = str(material_id)
        if not text or not text.strip():
            logger.warning(f"No text to index for material {mid}")
            return 0

        joined, page_ranges = self._split_pages(text)
        raw_chunks = split_text_with_spans(joined, self.chunk_size, self.chunk_overlap)
        if not raw_chunks:
            logger.warning(f"No chunks produced for material {mid}")
            return 0

        kept: list[tuple[str, int | None, str | None]] = []
        previous_text = ""
        for chunk_text, start in raw_chunks:
            cleaned = chunk_filter.clean_text(chunk_text)
            if chunk_filter.is_noise(cleaned):
                continue
            if previous_text and chunk_filter.is_duplicate(cleaned, previous_text):
                continue
            page = self._page_for_offset(page_ranges, start)
            heading = self._heading_before(joined, start)
            kept.append((cleaned, page, heading))
            previous_text = cleaned

        if not kept:
            logger.warning(f"All chunks for material {mid} turned out to be noise")
            return 0

        truncated = self._truncate_to_budget(kept)
        if len(truncated) < len(kept):
            indexed_tokens = sum(estimate_tokens(t) for t, _p, _h in truncated)
            logger.warning(
                f"Material {mid}: indexed only first {len(truncated)} of "
                f"{len(kept)} chunks (~{indexed_tokens} of {MAX_INDEX_TOKENS} tokens) "
                f"— document is too large, the rest is not indexed"
            )
            kept = truncated

        vectors = await self.embeddings.embed_batch([t for t, _p, _h in kept])
        for ordinal, ((chunk_text, page, heading), vec) in enumerate(zip(kept, vectors)):
            chunk_id = f"{mid}:{ordinal:06d}"
            await self._store.add(
                chunk_id, chunk_text, np.asarray(vec), mid,
                page_number=page, heading=heading, ordinal=ordinal,
            )
        logger.info(f"Indexed {len(kept)} chunks for material {mid}")
        return len(kept)

    async def has_material(self, material_id: str | int) -> bool:
        return await self._store.has_material(str(material_id))

    async def indexed_materials(self) -> set[str]:
        return await self._store.materials_indexed()

    # ---- отбор чанков ----------------------------------------------------

    @staticmethod
    def _spread_indices(total: int, limit: int) -> list[int]:
        """Равномерно выбрать `limit` индексов из диапазона `0..total-1`.

        Зачем: раньше брались первые N чанков документа, и вторая половина
        лекции в тест не попадала **никогда**. Равномерная выборка покрывает
        весь документ. Индексы строго возрастают, поэтому порядок
        документа сохраняется.
        """
        if limit <= 0 or total <= 0:
            return []
        if total <= limit:
            return list(range(total))
        if limit == 1:
            return [0]
        step = (total - 1) / (limit - 1)
        return sorted({int(round(i * step)) for i in range(limit)})

    async def context_for_materials(
        self,
        material_ids: list[str | int],
        max_chunks_total: int = 120,
    ) -> list[tuple[str, list[ChunkRef]]]:
        """Собрать контекст по списку материалов для генерации теста.

        Возвращает список кортежей (material_id, [ChunkRef]) в исходном
        порядке материалов. Per-material лимит распределяется равномерно
        (max_chunks_total // N), минимум 2 чанка на материал.

        Чанки берутся **размазанными по всему документу**, а не префиксом:
        материал на 400 чанков при лимите 120 раньше давал только первые 120
        (т.е. первую треть лекции), и вторая половина в тест не попадала.

        Метки (`C1`, `C2`, …) сквозные на весь контекст, не на материал: в
        дайджесте они однозначно указывают на чанк, и вопрос ссылается ровно
        на один из них.

        Пропускает материалы, которые не проиндексированы — вызывающий код
        решает, что с этим делать.
        """
        ids = [str(m) for m in material_ids]
        if not ids:
            return []
        per_mat = max(2, max_chunks_total // max(1, len(ids)))
        out: list[tuple[str, list[ChunkRef]]] = []
        counter = 0
        for mid in ids:
            all_hits = await self._store.get_chunks(mid)
            if not all_hits:
                continue
            idxs = self._spread_indices(len(all_hits), per_mat)
            chunks: list[ChunkRef] = []
            for i in idxs:
                h = all_hits[i]
                counter += 1
                chunks.append(ChunkRef(
                    ref=f"C{counter}",
                    chunk_id=normalize_chunk_id(h.chunk_id),
                    text=h.text,
                    page_number=h.page_number,
                    heading=h.heading,
                    ordinal=h.ordinal,
                ))
            out.append((mid, chunks))
        return out

    async def all_chunks_for_materials(
        self, material_ids: list[str | int]
    ) -> list[tuple[str, list[ChunkRef]]]:
        """Все чанки всех материалов в порядке документа, с теми же сквозными
        метками `C1…`, что и в `context_for_materials`.

        Основной путь генерации это не использует: там материал режется
        `select_chunks_for_materials` (ровно N чанков окнами по документу).
        Метод остался как «весь материал одним списком» — сейчас им пользуются
        только тесты.
        """
        ids = [str(m) for m in material_ids]
        if not ids:
            return []
        out: list[tuple[str, list[ChunkRef]]] = []
        counter = 0
        for mid in ids:
            hits = await self._store.get_chunks(mid)
            if not hits:
                continue
            chunks: list[ChunkRef] = []
            for h in hits:
                counter += 1
                chunks.append(ChunkRef(
                    ref=f"C{counter}",
                    chunk_id=normalize_chunk_id(h.chunk_id),
                    text=h.text,
                    page_number=h.page_number,
                    heading=h.heading,
                    ordinal=h.ordinal,
                ))
            out.append((mid, chunks))
        return out

    async def select_chunks_for_materials(
        self,
        material_ids: list[str | int],
        num_questions: int,
        rng: random.Random,
    ) -> list[tuple[str, list[ChunkRef]]]:
        """Отобрать N чанков из всех материалов — окнами со случайными разрывами.

        Бюджет теста — N чанков (по одному на вопрос), а не «все подряд»:
        материал на 800 чанков при 10 вопросах раньше уходил в модель целиком
        и стоил как map-reduce. Здесь в модель попадают ровно N чанков,
        разложенных окнами по всему документу (`chunk_selection`).

        Материалы склеиваются в один список в порядке «сначала первый, потом
        второй», окна режут этот список — поэтому крупный материал не
        вытесняет мелкий: если документов несколько, каждый попадает в своё
        окно по общей пропорции.

        Метки `C1…` нумеруются **по отобранным** чанкам и сквозные на весь
        контекст: в промпте видны только они, поэтому `enum` в JSON Schema
        перечисляет ровно те метки, которые модель может назвать.
        """
        ids = [str(m) for m in material_ids]
        if not ids or num_questions <= 0:
            return []

        flat: list[tuple[str, Hit]] = []
        for mid in ids:
            for h in await self._store.get_chunks(mid):
                flat.append((mid, h))
        if not flat:
            return []

        idxs = select_chunk_indices(len(flat), num_questions, rng)
        if not idxs:
            return []

        groups: dict[str, list[ChunkRef]] = {}
        order: list[str] = []
        counter = 0
        for i in idxs:
            mid, h = flat[i]
            if mid not in groups:
                groups[mid] = []
                order.append(mid)
            counter += 1
            groups[mid].append(ChunkRef(
                ref=f"C{counter}",
                chunk_id=normalize_chunk_id(h.chunk_id),
                text=h.text,
                page_number=h.page_number,
                heading=h.heading,
                ordinal=h.ordinal,
            ))
        return [(mid, groups[mid]) for mid in order]

    async def count_material_chunks(self, material_ids: list[str | int]) -> int:
        """Суммарное число чанков по материалам."""
        ids = [str(m) for m in material_ids]
        if not ids:
            return 0
        total = 0
        for mid in ids:
            total += await self._store.get_chunk_count(mid)
        return total

    async def material_volume(self, material_ids: list[str | int]) -> MaterialVolume:
        """Суммарный объём материалов — страницы, чанки и символы.

        Размер теста — функция объёма материала, а не оценки модели: объём
        считается детерминированно, по страницам (PDF) или по символам
        (остальные форматы). См. `app/services/test_size.py`.

        Чанки и символы складываются всегда, а страницы — только если номера
        страниц известны у ВСЕХ материалов. Иначе страницы неизвестны
        (`None`), и объём оценивается по символам: складывать страницы
        частично известного набора нельзя — получится число, которое выглядит
        точным, но им не является.
        """
        ids = [str(m) for m in material_ids]
        if not ids:
            return MaterialVolume(pages=None, chunks=0, chars=0)

        chunks = 0
        chars = 0
        pages = 0
        pages_known = True
        for mid in ids:
            vol = await self._store.get_material_volume(mid)
            chunks += vol.chunks
            chars += vol.chars
            if vol.pages is None:
                pages_known = False
            else:
                pages += vol.pages
        return MaterialVolume(
            pages=pages if pages_known else None,
            chunks=chunks,
            chars=chars,
        )

    async def answer(
        self,
        material_id: str | int,
        question: str,
        top_k: int = 4,
        retrieve_n: int | None = None,
        rerank: bool = False,
    ) -> RAGAnswer:
        """Two-stage retrieval: vector store → optional reranker → LLM.

        1. Берём `retrieve_n` (по умолчанию `top_k`) ближайших чанков по cosine.
        2. Если `retrieve_n > top_k` И `rerank=True`, прогоняем кандидатов через
           LLM-reranker (LLM-as-judge, +1 API-вызов) и оставляем top-`top_k`.
           Если rerank недоступен — фоллбек на косинус-порядок.
        3. Если `retrieve_n > top_k` без rerank — просто режем head по cosine.
        4. По top-`top_k` чанкам собираем контекст, отдаём LLM.
        """
        mid = str(material_id)
        if not await self._store.has_material(mid):
            return RAGAnswer(answer=self.NO_INFO_ANSWER, sources=[])
        q_vec = np.asarray(await self.embeddings.embed(question))
        candidate_n = max(int(retrieve_n or top_k), top_k)
        candidates = await self._store.search(q_vec, top_k=candidate_n, material_id=mid)
        if not candidates:
            return RAGAnswer(answer=self.NO_INFO_ANSWER, sources=[])
        if rerank and candidate_n > top_k:
            candidates = await self.reranker.rerank(question, candidates, top_k=top_k)
        else:
            candidates = candidates[:top_k]
        context = "\n\n---\n\n".join(h.text for h in candidates)
        prompt = (
            f"Вопрос студента: {question}\n\n"
            f"<context>\n{context}\n</context>\n\n"
            f"Ответь на вопрос студента."
        )
        answer = await self.llm.chat(prompt)
        return RAGAnswer(answer=answer, sources=candidates)
