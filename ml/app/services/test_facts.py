"""Сбор проверяемых фактов по всему документу (map → reduce).

Зачем: при генерации теста материал должен быть покрыт ЦЕЛИКОМ, а не первыми
N чанками. Для больших документов (400+ чанков) даже 120 выбранных чанков —
это меньше трети текста, и вопросы получаются однобокими.

Механика в два прохода:
  MAP — режем чанки на пачки (по ~24 чанка), LLM выписывает из каждой пачки
        проверяемые факты с меткой блока-источника.
  REDUCE — сливаем факты, объединяем похожие темы, отбираем до max_facts
        фактов так, чтобы на каждую тему пришлось 3–4 вопроса, и темы
        чередовались (вопросы по одной теме не стоят рядом).

Служебный текст (шапки ведомств, оглавление, номера страниц, разделители)
фактами не считается — иначе тест получит вопросы вроде «в каком
министерстве выдан документ».
"""

from __future__ import annotations

import random
from collections import Counter
from dataclasses import dataclass
from typing import Any

from loguru import logger

from app.contracts import MAX_QUESTIONS
from app.services.llm import LLMClient
from app.services.rag import ChunkRef

# Сколько чанков уходит в один map-вызов. 24 чанка — примерно 8–12 страниц
# текста: достаточно, чтобы у LLM был контекст, и не столько, чтобы ответ
# обрезался по лимиту токенов.
DEFAULT_BATCH_SIZE = 24

# Потолок фактов с одного блока (правило из промпта, продублированное в коде):
# иначе один простынный блок съест всю пачку, и темы остальных блоков не
# попадут в тест.
MAX_FACTS_PER_CHUNK = 12

# Потолок фактов на пачку: страховка от вырожденно-подробного ответа модели.
MAX_FACTS_PER_BATCH = 48

# Темы, которые встретились 1–2 раза, считаем «шумными» и сливаем в самую
# частую тему: иначе в тесте окажется пять тем по одному вопросу вместо
# трёх тем по четыре вопроса — материал покрыт, но неравномерно.
RARE_TOPIC_MAX = 2


@dataclass
class Fact:
    """Проверяемый факт, выписанный из одного блока материала."""

    __test__ = False  # не pytest-класс

    text: str        # формулировка проверяемого факта
    chunk_ref: str   # метка блока-источника ("C7") — на неё ссылается вопрос
    topic: str       # тема факта

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "Fact":
        """Собрать факт из словаря ответа LLM.

        Raises:
            KeyError: нет обязательного ключа.
            ValueError: текст или тема пустые — такой факт в тест не годится.
        """
        text = str(d["fact"]).strip()
        chunk_ref = str(d["chunk_ref"]).strip()
        topic = str(d["topic"]).strip()
        if not text:
            raise ValueError("fact text must not be empty")
        if not topic:
            raise ValueError("fact topic must not be empty")
        return cls(text=text, chunk_ref=chunk_ref, topic=topic)


@dataclass
class FactSet:
    """Набор отобранных фактов и их темы (индексы совпадают)."""

    __test__ = False  # не pytest-класс

    facts: list[Fact]      # len <= max_facts; темы повторяются (3-4 на тему)
    topics: list[str]      # len == len(facts); topics[i] — тема факта facts[i]


# ============================================================================
#  MAP: факты из пачек чанков
# ============================================================================

def _map_prompt() -> str:
    """Системный промпт map-фазы: разбор пачки блоков на факты.

    Ключевое правило — второе: служебный текст (шапки, реквизиты, оглавление,
    номера страниц) содержанием предмета НЕ является. Без этого правила
    модель охотно выписывает факты вида «документ издан министерством», и
    тест получает вопросы о реквизитах вместо вопросов по предмету.
    """
    return """\
Ты — методист, который разбирает учебный материал на проверяемые факты.

Твоя задача — выписать из переданных блоков факты, по которым потом можно
составить вопросы. Вопросы ты не пишешь — только факты.

Правила:
1. Факт — это то, что можно спросить и что можно однозначно проверить:
   определение, свойство, формула, правило, пример, классификация, условие.
2. Каждый факт — из ОДНОГО блока. chunk_ref — ровно та метка, что стоит
   в квадратных скобках у этого блока (например «C7»).
3. НЕ выписывай факты из служебного текста: шапки ведомств, реквизиты,
   оглавление, номера страниц, разделители — это не содержание предмета,
   такие блоки пропускай.
4. Не выдумывай: нет в блоке — нет факта.
5. Не больше 12 фактов с одного блока.
6. topic — короткое название темы (2-5 слов). Одинаковые по смыслу факты
   должны носить одну и ту же тему.

Формат ответа — СТРОГО один JSON-объект:
{"facts": [{"fact": "<формулировка факта>", "chunk_ref": "<C7>", "topic": "<тема>"}]}
Никакого текста до или после JSON.
"""


def _facts_schema(chunk_refs: list[str]) -> dict[str, Any]:
    """JSON Schema ответа map-фазы.

    `chunk_ref` ограничен enum'ом реальных меток пачки: модель не может
    сослаться на блок, которого в пачке нет. Дополнительную проверку в коде
    всё равно делаем — на деградации провайдера до `json_object` enum не
    защищает.
    """
    return {
        "type": "object",
        "additionalProperties": False,
        "required": ["facts"],
        "properties": {
            "facts": {
                "type": "array",
                "maxItems": min(MAX_FACTS_PER_CHUNK * max(len(chunk_refs), 1), MAX_FACTS_PER_BATCH),
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["fact", "chunk_ref", "topic"],
                    "properties": {
                        "fact": {"type": "string"},
                        "chunk_ref": {"type": "string", "enum": list(chunk_refs)},
                        "topic": {"type": "string"},
                    },
                },
            },
        },
    }


def _format_batch(batch: list[ChunkRef]) -> str:
    """Текст пачки для промпта: каждый блок помечен своей меткой.

    Метка стоит в квадратных скобках — ровно так, как её потом ищет модель
    в `chunk_ref`.
    """
    return "\n\n".join(f"[{c.ref}] {c.text}" for c in batch)


def _make_validator(allowed_refs: set[str]):
    """Валидатор ответа map-фазы: список `Fact` для этой пачки.

    Правила проверки:
      - `chunk_ref` должен быть из меток пачки; чужая метка (или выдуманная)
        отбрасывается, а не роняет весь ответ: один мусорный факт не должен
        стоить нам остальных фактов пачки;
      - с одного блока — не больше MAX_FACTS_PER_CHUNK фактов.
    """
    def _validate(data: dict[str, Any]) -> list[Fact]:
        raw = data.get("facts")
        if not isinstance(raw, list):
            raise ValueError("facts must be a list")
        per_chunk: Counter[str] = Counter()
        out: list[Fact] = []
        for item in raw:
            if not isinstance(item, dict):
                raise ValueError("fact must be an object")
            fact = Fact.from_dict(item)
            if fact.chunk_ref not in allowed_refs:
                logger.warning(
                    f"TestFacts: chunk_ref={fact.chunk_ref!r} не из этой пачки — факт отброшен"
                )
                continue
            if per_chunk[fact.chunk_ref] >= MAX_FACTS_PER_CHUNK:
                continue
            per_chunk[fact.chunk_ref] += 1
            out.append(fact)
        return out

    return _validate


async def _map_batch(llm: LLMClient, batch: list[ChunkRef]) -> list[Fact]:
    """Один map-вызов: факты из одной пачки чанков.

    Raises:
        Exception: что угодно от LLM — вызывающий код ловит и идёт дальше.
    """
    refs = [c.ref for c in batch]
    allowed = set(refs)
    user_message = (
        f"Блоки материала:\n{_format_batch(batch)}\n\n"
        f"Выпиши проверяемые факты. Метки блоков: {', '.join(refs)}."
    )
    facts = await llm.chat_json(
        user_message,
        validator=_make_validator(allowed),
        system_prompt=_map_prompt(),
        schema=_facts_schema(refs),
    )
    return list(facts or [])


# ============================================================================
#  REDUCE: слияние тем и отбор фактов
# ============================================================================

def _normalize_topic(topic: str) -> str:
    """Ключ темы: lowercase + схлопнутые пробелы.

    Нужен, чтобы «Формулы» и « формулы  » считались одной темой. Слияние по
    похожеству строк здесь НЕ делается — это задача LLM (тема приходит уже
    нормализованной по смыслу); наш ключ только снимает различия в регистре
    и пробелах.
    """
    return " ".join(topic.lower().split())


def _merge_rare_topics(
    groups: dict[str, list[Fact]],
    first_seen: dict[str, int],
    max_facts: int,
) -> dict[str, list[Fact]]:
    """Слить редкие темы (1–2 факта) в самую частую.

    Зачем: тема с одним фактом даст один вопрос — такой теме в тесте не
    место. Сливая её в самую частую, мы получаем несколько тем, покрытых
    равномерно (3–4 вопроса на тему), вместо двадцати тем по одному вопросу.

    Ограничения, без которых слияние ломает покрытие:
      - доминирующая тема не должна набрать больше фактов, чем ей достанется
        вопросов: её справедливая доля — `max_facts // 3` (минимум три
        вопроса на тему). Иначе тема «съест» материал, а вопросов по ней
        всё равно будет немного;
      - слить ВСЕ темы в одну нельзя (тест станет «вопросами по первому
        разделу»), поэтому одну тему всегда оставляем.
    """
    if len(groups) <= 1:
        return groups
    counts = {k: len(v) for k, v in groups.items()}
    # Самая частая тема; при равенстве — та, что встретилась раньше.
    dominant = max(counts, key=lambda k: (counts[k], -first_seen[k]))
    rare = [k for k in groups if k != dominant and counts[k] <= RARE_TOPIC_MAX]
    if not rare:
        return groups

    # Сколько фактов доминирующая тема может взять на себя, оставаясь в
    # своей справедливой доле вопросов.
    budget = max(counts[dominant], max_facts // 3)
    to_merge: list[str] = []
    dominant_size = counts[dominant]
    for key in sorted(rare, key=lambda k: (counts[k], first_seen[k])):
        if dominant_size + counts[key] > budget:
            continue
        to_merge.append(key)
        dominant_size += counts[key]

    # Хотя бы одну тему оставляем: тест из одной темы — не тест. Оставляем
    # самую крупную из остальных — у неё шанс набрать свою квоту.
    others = [k for k in groups if k != dominant and k not in to_merge]
    if not others:
        if not to_merge:
            return groups
        keep = to_merge.pop()
        others = [keep]

    merged: dict[str, list[Fact]] = {}
    for key, facts in groups.items():
        if key in to_merge:
            merged.setdefault(dominant, []).extend(facts)
        else:
            merged.setdefault(key, []).extend(facts)
    return merged


def _allocate(groups: dict[str, list[Fact]], first_seen: dict[str, int], max_facts: int) -> dict[str, int]:
    """Сколько вопросов достанется каждой теме — метод наибольших остатков.

    База `max_facts // m`, остаток раздаётся темам с наибольшей долей фактов
    (при равенстве — по порядку появления). Темам, которым досталось 0,
    вопросов не будет — они выпадают из теста совсем.
    """
    m = len(groups)
    if m == 0:
        return {}
    total = sum(len(v) for v in groups.values()) or 1
    shares = {k: len(v) / total for k, v in groups.items()}
    base = max_facts // m
    remainder = max_facts % m
    ranked = sorted(groups, key=lambda k: (-shares[k], first_seen[k]))
    allocation = {k: base for k in groups}
    for key in ranked[:remainder]:
        allocation[key] += 1
    # Не просим с темы больше, чем у неё есть фактов; освободившееся место
    # раздаём темам, у которых ещё есть запас.
    allocation = {k: min(v, len(groups[k])) for k, v in allocation.items()}
    leftover = max_facts - sum(allocation.values())
    while leftover > 0:
        candidates = [k for k in groups if allocation[k] < len(groups[k])]
        if not candidates:
            break
        for key in sorted(candidates, key=lambda k: (-shares[k], first_seen[k])):
            if leftover == 0:
                break
            allocation[key] += 1
            leftover -= 1
    return allocation


def _shuffle_topics(pairs: list[tuple[str, Fact]], rng: random.Random) -> list[tuple[str, Fact]]:
    """Перетасовать факты так, чтобы соседние темы различались.

    Блок «сначала 10 вопросов по теме A, потом 10 по теме B» читается как
    экзаменационный срез одной главы, а не как тест.

    Способ: идём слева направо и каждый раз берём факт из темы, отличной от
    предыдущей; если таких тем больше одной — выбираем ту, у которой
    осталось больше всего фактов, при равенстве — случайно. Жадный выбор
    «самой частой из отличных» не оставляет тему с самым большим остатком
    на потом, поэтому соседние темы различаются всегда (кроме вырожденного
    случая, когда тема одна и вопросов иначе не расставить).
    """
    by_topic: dict[str, list[tuple[str, Fact]]] = {}
    for topic, fact in pairs:
        by_topic.setdefault(topic, []).append((topic, fact))
    for items in by_topic.values():
        rng.shuffle(items)

    remaining = {t: len(items) for t, items in by_topic.items()}
    ordered: list[tuple[str, Fact]] = []
    last_topic: str | None = None
    while remaining:
        candidates = [t for t in remaining if t != last_topic]
        if not candidates:
            # Осталась одна тема — её факты идут подряд, иначе тест не собрать.
            candidates = list(remaining)
        best = max(remaining[t] for t in candidates)
        pool = [t for t in candidates if remaining[t] == best]
        topic = rng.choice(pool)
        ordered.append(by_topic[topic].pop())
        remaining[topic] -= 1
        if remaining[topic] == 0:
            del remaining[topic]
        last_topic = topic
    return ordered


def _reduce_facts(
    facts: list[Fact],
    *,
    max_facts: int,
    rng: random.Random,
) -> list[Fact]:
    """Отобрать до max_facts фактов с равномерным покрытием тем.

    Шаги: нормализация и слияние точных дублей названий → слияние редких
    тем в самую частую → распределение квот методом наибольших остатков →
    случайный выбор фактов внутри темы (поэтому повторный запуск на том же
    материале даёт другой тест) → перестановка с чередованием тем.
    """
    groups: dict[str, list[Fact]] = {}
    spellings: dict[str, Counter[str]] = {}
    first_seen: dict[str, int] = {}
    for idx, fact in enumerate(facts):
        key = _normalize_topic(fact.topic)
        groups.setdefault(key, []).append(fact)
        spellings.setdefault(key, Counter())[fact.topic] += 1
        first_seen.setdefault(key, idx)
    groups = _merge_rare_topics(groups, first_seen, max_facts)
    allocation = _allocate(groups, first_seen, max_facts)

    pairs: list[tuple[str, Fact]] = []
    for key, topic_facts in groups.items():
        count = allocation.get(key, 0)
        if count <= 0:
            continue
        # Каноническое название темы — самое частое написание среди её фактов.
        canonical = spellings.get(key, Counter()).most_common(1)[0][0] if key in spellings else key
        pool = list(topic_facts)
        for fact in rng.sample(pool, min(count, len(pool))):
            pairs.append((canonical, Fact(text=fact.text, chunk_ref=fact.chunk_ref, topic=canonical)))

    ordered = _shuffle_topics(pairs, rng)
    return [fact for _, fact in ordered]


# ============================================================================
#  Публичный API
# ============================================================================

async def collect_facts(
    llm: LLMClient,
    chunks: list[ChunkRef],
    *,
    batch_size: int = DEFAULT_BATCH_SIZE,
    max_facts: int = MAX_QUESTIONS,
    rng: random.Random | None = None,
) -> FactSet:
    """Собрать проверяемые факты по всему документу (map → reduce).

    Чанки режутся на пачки по `batch_size`; каждая пачка — один вызов LLM,
    который выписывает из неё факты с меткой блока-источника. Дальше факты
    всех пачек сливаются: точные дубли названий тем схлопываются, редкие
    темы поглощаются самой частой, квоты по темам раздаются методом
    наибольших остатков, факты внутри темы выбираются случайно (поэтому два
    запуска на одном материале дают разные тесты), а порядок перетасовывается
    так, чтобы вопросы по одной теме не шли подряд.

    Args:
        llm: клиент LLM (`app.services.llm.LLMClient`).
        chunks: чанки материала с метками (`ChunkRef.ref`).
        batch_size: сколько чанков уходит в один map-вызов.
        max_facts: сколько фактов максимум (по умолчанию `MAX_QUESTIONS`).
        rng: генератор случайных чисел — для воспроизводимости в тестах.
            По умолчанию `random.Random()` (каждый запуск — другой набор).

    Returns:
        FactSet: факты (не больше `max_facts`) и их темы.

    Raises:
        RuntimeError: фактов не набралось ни одного — ни пачка не ответила,
            либо все ответы были пустыми/невалидными. Молча возвращать пустой
            набор нельзя: генератору нечего превращать в вопросы.
    """
    rng = rng or random.Random()
    if not chunks:
        raise RuntimeError("TestFacts: чанки не переданы — собирать нечего")

    batch_size = max(1, int(batch_size))
    max_facts = max(1, int(max_facts))
    batches = [chunks[i:i + batch_size] for i in range(0, len(chunks), batch_size)]

    collected: list[Fact] = []
    for idx, batch in enumerate(batches, start=1):
        try:
            facts = await _map_batch(llm, batch)
        except Exception as e:
            # Одна упавшая пачка не должна ронять весь сбор: остальные пачки
            # ещё могут дать факты, и тест лучше неполный, чем никакой.
            logger.warning(
                f"TestFacts: пачка {idx}/{len(batches)} не обработана "
                f"({type(e).__name__}: {e}) — идём дальше"
            )
            continue
        collected.extend(facts)

    if not collected:
        raise RuntimeError(
            f"TestFacts: не удалось собрать ни одного факта "
            f"({len(batches)} пачек по {batch_size} чанков)"
        )

    logger.info(
        f"TestFacts: собрано {len(collected)} фактов из {len(batches)} пачек, "
        f"в тест пойдёт не больше {max_facts}"
    )
    selected = _reduce_facts(collected, max_facts=max_facts, rng=rng)
    return FactSet(
        facts=selected,
        topics=[f.topic for f in selected],
    )
