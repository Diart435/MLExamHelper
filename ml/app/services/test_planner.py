"""Планировщик ТЕМ теста: по каким темам спросить известное число вопросов.

Размер теста планировщик НЕ определяет. Размер считает код — по объёму
материала (`app/services/test_size.py`: страницы → вопросы по таблице
владельца, промежуточные значения — линейно). Планировщик получает уже
готовое N и отвечает только за ТЕМЫ.

Почему всё равно отдельный вызов LLM, а не «пусть генератор сам придумает
темы»:

  Число вопросов зашито в JSON Schema генератора (`minItems = maxItems = N`).
  Это жёсткая гарантия, что модель не вернёт 25 вопросов вместо 10 — на
  free-моделях провайдера (RouterAI) мусорный JSON иначе не редкость. Если
  поручить модели выбрать N в том же вызове, схема ослабеет до `minItems=1,
  maxItems=30` и брак вернётся.

  Планировщик отвечает ДО генерации → N известен → схема остаётся жёсткой.
  Бонус: мы видим, по каким темам идёт тест (темы из `topics`), и эти же темы
  уходят в промпт генератора — вопросы почти не дублируются.

Темы идут ГРУППАМИ, а не по одной на вопрос: планировщик возвращает
`[{"topic": "...", "count": 4}, ...]` — сколько вопросов ожидается на каждую
тему. На 30 вопросов это ~8 тем по 3-4 вопроса. Арифметику (сколько вопросов
досталось каждой теме) считает КОД, а не модель: веса `count` разворачиваются
в список длиной ровно N методом наибольших остатков. Мусор от LLM (сумма
count'ов не совпала с N, count = 0, пустая тема) не ломает план — план всё
равно приводится к корректному распределению.

Планировщик видит ровно тот же контекст, что и генератор: обещать 30 вопросов
по чанкам, которых у нас нет, нельзя — генерировать придётся по этому же тексту.

Границы размера (1..30, `MIN_QUESTIONS`/`MAX_QUESTIONS` в `app/contracts.py`)
действуют и здесь: N приходит из кода, но клампится в эти рамки — на всякий
случай, если объём материала посчитан неудачно.

Backend в выборе размера не участвует: поля `amount_questions` в контракте
нет (v4.2). Сложность теста на размер не влияет — она влияет только на микс
типов вопросов (`question_mix` в `test_generator.py`).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from loguru import logger

from app.contracts import MAX_QUESTIONS, MIN_QUESTIONS
from app.services.llm import LLMClient


def _planner_prompt(num_questions: int) -> str:
    """Промпт планировщика: дать темы для известного числа вопросов.

    Размер N приходит снаружи (его посчитал код по объёму материала) — планировщик
    его не выбирает и не оспаривает. Он отвечает только за ТЕМЫ.

    Темы возвращаются С КОЛИЧЕСТВОМ (`count`): тема — это раздел/понятие, по
    которому можно задать несколько РАЗНЫХ вопросов, поэтому на 30 вопросов
    ожидается ~8 тем по 3-4 вопроса, а не 30 тем по одному. Саму арифметику
    (сколько вопросов достанется каждой теме) потом считает код.
    """
    return f"""\
Ты — преподаватель, который готовит тест по учебным материалам.
Твоя задача — НЕ писать вопросы, а дать ТЕМЫ, по которым будет задан тест
из {num_questions} вопросов.

Правила:
1. Перебери материал и выдели разделы и понятия, по которым можно задать
   несколько РАЗНЫХ вопросов: определения, свойства, формулы, правила, примеры,
   даты, классификации.
2. Не выдумывай: если в материале нет информации о чём-то — этого не будет ни в
   вопросе, ни в теме.
3. Темы возвращаются С КОЛИЧЕСТВОМ (`count`): тема — это раздел или понятие, по
   которому можно задать несколько РАЗНЫХ вопросов.
   - на каждую тему приходится 3-4 вопроса;
   - всего тем примерно {num_questions} / 3.5 (на 30 вопросов — около 8 тем);
   - если тема может тянуть меньше 3 вопросов — объедини её с соседней.
4. Если две темы очень похожи (разные формулировки одного и того же) — объедини
   их в одну тему.
5. Название темы — короткое, 2-6 слов, по-русски, без номеров и кавычек.

Формат ответа — СТРОГО один JSON-объект:
{{"topics": [{{"topic": "<тема>", "count": <3-4>}}]}}
Никакого текста до или после JSON.
"""


def _plan_schema() -> dict[str, Any]:
    """JSON Schema ответа планировщика.

    В схеме только `topics` — размер планировщику не подлежит: он приходит из
    кода (`test_size.py`), и поле `num_questions` в ответе модели было бы
    вторым источником правды о размере. Схема со `required: ["topics"]` и
    `additionalProperties: False` запрещает модели вернуть лишнее поле.

    `topics` — массив объектов `{topic, count}`: тема и желаемое количество
    вопросов на неё. Схема не может запретить модели вернуть неверную сумму
    count'ов — это делает код при разборе ответа.
    """
    return {
        "type": "object",
        "additionalProperties": False,
        "required": ["topics"],
        "properties": {
            "topics": {
                "type": "array",
                "minItems": 1,
                "maxItems": MAX_QUESTIONS,
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["topic", "count"],
                    "properties": {
                        "topic": {"type": "string"},
                        "count": {
                            "type": "integer",
                            "minimum": 1,
                            "maximum": MAX_QUESTIONS,
                        },
                    },
                },
            },
        },
    }


# Схема планировщика — с жёсткими границами 1..30.
PLAN_SCHEMA: dict[str, Any] = _plan_schema()


@dataclass
class TestPlan:
    """План теста: сколько вопросов и на какие темы.

    Инвариант: `len(topics) == num_questions`, темы в списке ПОВТОРЯЮТЯ — по
    одной строке на вопрос. Тема одна на несколько вопросов, поэтому список
    содержит её столько раз, сколько вопросов ей досталось.
    """

    __test__ = False  # не pytest-класс

    num_questions: int
    topics: list[str]

    @classmethod
    def from_dict(cls, d: dict, num_questions: int) -> "TestPlan":
        """Собрать план из ответа LLM.

        Число вопросов N берётся из аргумента, а НЕ из ответа модели: размер
        посчитан кодом по объёму материала (`test_size.py`), и второго
        источника правды о размере быть не должно. Поле `num_questions` в
        ответе модели просто игнорируется.

        `topics` принимается в двух форматах:
          - старый (совместимость): список строк, ровно `num_questions` штук,
            одна тема = один вопрос;
          - новый: список объектов `{"topic": "...", "count": N}` — сколько
            вопросов ожидается на каждую тему.

        N вне [1..30] — обрезаем по границам и логируем: размер приходит из
        кода, но на всякий случай границы контракта (1..30) соблюдаются
        жёстко.

        Raises:
            ValueError: план не согласован — тем меньше, чем вопросов (достроить
                        их нечем), или тема пустая. `chat_json` на такой ответ ретраит.
        """
        n = int(num_questions)
        if not (MIN_QUESTIONS <= n <= MAX_QUESTIONS):
            clamped = max(MIN_QUESTIONS, min(MAX_QUESTIONS, n))
            logger.warning(
                f"TestPlanner: num_questions={n} вне "
                f"[{MIN_QUESTIONS}, {MAX_QUESTIONS}] — берём {clamped}"
            )
            n = clamped
        raw_topics = d.get("topics") or []
        if not isinstance(raw_topics, list):
            raise ValueError("topics must be a list")
        if not raw_topics:
            raise ValueError("topics must not be empty")
        if isinstance(raw_topics[0], dict):
            return cls._from_grouped_topics(raw_topics, n)
        return cls._from_plain_topics(raw_topics, n)

    @classmethod
    def _from_plain_topics(cls, raw_topics: list, n: int) -> "TestPlan":
        """Старый формат: список строк, ровно `n` штук (одна тема = вопрос)."""
        topics = [str(t).strip() for t in raw_topics]
        if len(topics) > n:
            logger.warning(
                f"TestPlanner: тем {len(topics)} больше, чем вопросов {n} — обрезаем"
            )
            topics = topics[:n]
        if len(topics) != n:
            raise ValueError(f"topics count {len(topics)} != num_questions {n}")
        if any(not t for t in topics):
            raise ValueError("topics must not be empty")
        return cls(num_questions=n, topics=topics)

    @classmethod
    def _from_grouped_topics(cls, raw_topics: list, n: int) -> "TestPlan":
        """Новый формат: список объектов `{topic, count}`.

        Арифметика — наша, не модельная:
          1. невалидный `count` (< 1, не число) → 1; тема без имени → отброшена;
          2. точные дубли названий объединяются (count'ы суммируются);
          3. распределение на ровно `n` вопросов — метод наибольших остатков
             по весам `count` (база = n // m, остаток — темам с наибольшей
             дробной частью, при равенстве — по порядку в списке);
          4. темы, которым досталось 0 вопросов, отбрасываются;
          5. список разворачивается в длину `n`: тема повторяется `count` раз.
        """
        # 1. Собрать пары (тема, вес). Некорректный count → 1, пустая тема → вон.
        pairs: list[tuple[str, int]] = []
        for item in raw_topics:
            if not isinstance(item, dict):
                logger.warning(
                    f"TestPlanner: элемент topics не объект ({item!r}) — пропускаем"
                )
                continue
            raw_name = item.get("topic")
            name = str(raw_name).strip() if raw_name is not None else ""
            if not name:
                logger.warning("TestPlanner: тема без названия — пропускаем")
                continue
            count = _coerce_count(item.get("count"))
            pairs.append((name, count))

        if not pairs:
            raise ValueError("topics must not be empty")

        # 2. Точные дубли названий объединяем (сумма весов).
        merged: list[tuple[str, int]] = []
        index: dict[str, int] = {}
        for name, count in pairs:
            if name in index:
                pos = index[name]
                merged[pos] = (name, merged[pos][1] + count)
            else:
                index[name] = len(merged)
                merged.append((name, count))

        # 3. Нормализация на ровно n вопросов — метод наибольших остатков.
        m = len(merged)
        total = sum(c for _name, c in merged)
        base = n // m
        remainder = n - base * m
        exact = [n * c / total for _name, c in merged]
        # Дробная часть — то, что не вошло в базу. При равенстве дробей
        # побеждает тема, стоящая в списке раньше (стабильный порядок).
        order = sorted(
            range(m),
            key=lambda i: (-(exact[i] - base), i),
        )
        counts = [base] * m
        for i in order[:remainder]:
            counts[i] += 1

        # 4. Темы без вопросов выбрасываем.
        kept = [(merged[i][0], counts[i]) for i in range(m) if counts[i] > 0]
        if not kept:
            raise ValueError("topics must not be empty")

        # 5. Разворачиваем в список длиной ровно n.
        topics: list[str] = []
        for name, count in kept:
            topics.extend([name] * count)
        if len(topics) != n:
            # Страховка: развёртка обязана дать ровно n.
            logger.warning(
                f"TestPlanner: развёртка тем дала {len(topics)} вместо {n} — "
                f"добираем первой темой"
            )
            if len(topics) < n:
                topics.extend([kept[0][0]] * (n - len(topics)))
            else:
                topics = topics[:n]
        logger.info(
            f"TestPlanner: {len(kept)} тем на {n} вопросов: "
            f"{[(name, count) for name, count in kept]}"
        )
        return cls(num_questions=n, topics=topics)


def _coerce_count(raw: object) -> int:
    """Привести `count` к положительному целому.

    Мусор от модели (строка, None, 0, -5) не должен ломать план: такой вес
    трактуется как 1 (тема остаётся, но вопросов ей достанется мало).
    """
    try:
        count = int(raw)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return 1
    if count < 1:
        return 1
    return count


async def plan_test(llm: LLMClient, digest: str, num_questions: int) -> TestPlan:
    """По каким темам спросить известное число вопросов.

    Размер N приходит снаружи — его посчитал код по объёму материала
    (`app/services/test_size.py`). Планировщик отвечает только за темы и
    размер не пересматривает.

    Темы приходят с количеством (`{"topic": ..., "count": N}`) и разворачиваются
    в список длиной ровно `num_questions` — по одной строке на вопрос.

    Raises:
        RuntimeError: LLM не ответила валидным JSON (после ретраев).
    """
    user_message = (
        f"Материалы:\n{digest}\n\n"
        f"Дай темы для теста из {num_questions} вопросов."
    )
    plan = await llm.chat_json(
        user_message,
        validator=lambda d: TestPlan.from_dict(d, num_questions),
        system_prompt=_planner_prompt(num_questions),
        schema=_plan_schema(),
    )
    unique_topics = sorted(set(plan.topics))
    logger.info(
        f"TestPlanner: num_questions={plan.num_questions}, "
        f"тем={len(unique_topics)}, topics={unique_topics}"
    )
    return plan
