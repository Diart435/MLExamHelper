"""TestGenerator: собрать контекст по материалам и попросить LLM сгенерировать тест.

Контракт:
  - На входе: список material_ids + параметры теста (title, num_questions, difficulty).
  - На выходе: app.contracts.Test (валидный, прошедший через Test.from_dict).

Типы вопросов и их соотношение задаёт заказчик:

    | difficulty | single_choice | multi_choice | open_answer |
    |------------|---------------|-------------|-------------|
    | easy       | 70 %          | 30 %        | 0 %         |
    | medium     | 40 %          | 30 %        | 30 %        |
    | hard       | 10 %          | 30 %        | 60 %        |

Микс считаем МЫ (ML), а не backend: иначе пришлось бы держать две реализации
одного правила и синхронизировать их.

Логика:
  1. Считаем объём материала (RAGService.material_volume): страницы, чанки и
     символы. Число чанков выбирает путь сбора, а объём — размер теста:
       - материал влезает в контекст целиком (≤ MAX_CONTEXT_CHUNKS чанков) —
         берём его весь и работаем как раньше;
       - материал больше — идём через map-reduce (services/test_facts.py):
         LLM выписывает проверяемые факты по ВСЕМУ документу, темы берём оттуда
         же. Иначе «первые N чанков» — это меньше трети лекции, и вопросы
         получаются однобокими.
  2. Собираем текстовый «дайджест» с разделителями; каждый чанк помечен
     короткой меткой («C7»), по ней вопрос привязывается к источнику.
  3. Размер теста считает КОД по объёму материала (services/test_size.py): число
     страниц → число вопросов по таблице владельца (1 страница → 3 вопроса,
     2 → 5, 5 → 10, 10 → 15, 50 → 30, 100 → 30; промежуточные — линейно).
     Модель размер не выбирает. Планировщик (services/test_planner.py) зовётся
     только за ТЕМАМИ: «по каким темами спросить это число вопросов» (темы идут
     группами: 3-4 вопроса на тему).
  4. Считаем микс (question_mix) и раскладываем типы по вопросам (spread_types),
     чтобы они чередувались, а не шли блоками. Порядок ТЕМ перемешиваем
     (interleave_topics), чтобы вопросы по одной теме не стояли рядом.
  5. LLMClient.chat_json() с промптом и JSON Schema: ровно N вопросов нужных типов.
  6. Если LLM вернула неверный микс — ещё одна попытка с уточняющим промптом.
  7. Микс может ДЕГРАДИРОВАТЬ вниз по лестнице open_answer → multi_choice →
     single_choice: если из материала не получается содержательный открытый
     вопрос, вопрос заменяется закрытым по сути. Такой микс принимается (с
     подробным логом), потому что тест без вопросов хуже, чем тест с другим
     составом. Расхождение, которое НЕ объясняется сдвигом по лестнице (например
     модель навыдумала больше open_answer, чем просили) — ошибка модели, а не
     «материал не тянет»: вторая попытка, затем ValueError.
  8. Число вариантов ответа ограничено MAX_OPTIONS (5) в трёх местах: в промпте,
     в JSON Schema (maxItems) и детерминированной проверкой ответа. Обрезать
     лишние варианты нельзя — сдвинется answer_key.correct_index.

Никаких обращений к Redis, MinIO, файлам — сервис чистый и тестируется в юнитах.
"""

from __future__ import annotations

import heapq
import json
import math
import random
from dataclasses import dataclass
from typing import Any

from loguru import logger

from app.contracts import CreateTestTask, Test, TestQuestion
from app.services.llm import LLMClient, payloads_enabled
from app.services.option_order import shuffle_answer_options
from app.services.rag import ChunkRef, RAGService
from app.services.test_facts import Fact, collect_facts
from app.services.test_planner import plan_test
from app.services.test_size import pages_for_material, questions_for_pages


# Доли типов вопросов по уровню сложности (требование заказчика).
MIX_SHARES: dict[str, dict[str, float]] = {
    "easy": {"single_choice": 0.7, "multi_choice": 0.3, "open_answer": 0.0},
    "medium": {"single_choice": 0.4, "multi_choice": 0.3, "open_answer": 0.3},
    "hard": {"single_choice": 0.1, "multi_choice": 0.3, "open_answer": 0.6},
}

# Порядок типов в контракте и в примерах — от простого к сложному.
QUESTION_TYPE_ORDER = ("single_choice", "multi_choice", "open_answer")

# «Сложность» типа. Используется как тай-брейк: при равенстве долей/остатков
# побеждает более сложный тип — так микс смещается в сторону «сложнее», а не
# «проще».
TYPE_PRIORITY: dict[str, int] = {"open_answer": 3, "multi_choice": 2, "single_choice": 1}

# Чем определяется глубина вопроса внутри его типа.
#
# Глубина привязана к таксономии Блума: easy — «запомнить», medium — «понять и
# применить», hard — «проанализировать и оценить». Это не украшение: у easy
# ответ прямо назван в материале, у hard — ответ требует рассуждения, и тип
# вопроса при этом не меняется (сложность задаёт глубину, а не микс типов).
_DIFFICULTY_TEXT: dict[str, str] = {
    "easy": (
        "Уровень «запомнить» (таксономия Блума, remembering): термин, определение, "
        "формула, факт, дата, классификация. Ответ прямо назван в материале, "
        "вопрос закрывается однозначным коротким ответом — по образцу, без "
        "рассуждения. Базовое понимание, прямое применение по образцу."
    ),
    "medium": (
        "Уровень «понять и применить» (таксономия Блума, understanding / applying): "
        "объяснить своими словами, применить правило в новой ситуации, сравнить "
        "два понятия, привести пример, решить типовую задачу в два шага. Ответ "
        "выводится из материала, а не считывается из него. Применение и "
        "связывание: объяснить причину, связать факт с новой ситуацией."
    ),
    "hard": (
        "Уровень «проанализировать и оценить» (таксономия Блума, analyzing / "
        "evaluating): разобрать нестандартный пример, вывести следствие из правила, "
        "найти противоречие, оценить ограничение, связать две темы, обосновать "
        "вывод. Ответ требует рассуждения, а не цитаты: студент сам формулирует "
        "вывод. Анализ и обобщение."
    ),
}

# Первая попытка + одна догенерация с уточнением.
_MAX_GENERATION_ATTEMPTS = 2

# Сколько чанков материала влезает в контекст целиком. Пока материал меньше
# этой границы — он уходит в LLM как есть. Больше — включается map-reduce:
# «первые N чанков» большой лекции покрывают меньше трети материала, и тест
# получается однобоким.
#
# 120 чанков ≈ 32 000 токенов при окне модели в 1 048 576 — ограничивает не
# окно, а MAX_QUESTIONS (всё равно больше 30 вопросов не нужно) и качество:
# чем больше текста в одном запросе, тем сильнее «размытость внимания».
MAX_CONTEXT_CHUNKS = 120

# Сколько вариантов ответа допустимо в одном вопросе. Пять — потолок: больше
# вариантов студент не осилит, а качество вариантов падает (лишние «правдоподобные
# заглушки»).
#
# Ограничение держим в трёх местах, потому что одно правило в промпте не
# работает: JSON Schema у провайдера может деградировать до `json_object`
# (схема тогда не ограничивает ничего), а модель в свободном режиме
# расписывает варианты щедро. Поэтому: правило в промпте + жёсткий `maxItems`
# в схеме + детерминированная проверка ответа в коде. Проверка не «чинит»
# вопрос, а требует переделать — молча обрезать варианты нельзя, иначе
# `answer_key.correct_index` начнёт указывать на другой вариант.
MAX_OPTIONS = 5


def question_mix(num_questions: int, difficulty: str) -> dict[str, int]:
    """Сколько вопросов каждого типа нужно для теста заданной сложности.

    Доли переводятся в целые числа методом наибольших остатков: сначала
    floor по каждому типу, потом остаток (N − сумма) раздаётся типам с
    наибольшей дробной частью; при равенстве побеждает более сложный тип.

    Плюс гарантия: тип с наибольшей долей получает хотя бы один вопрос. Это
    и есть «характер» сложности — при N=1 тест easy остаётся single_choice,
    а hard — open_answer.

    Returns:
        {"single_choice": n, "multi_choice": n, "open_answer": n} — сумма равна N.

    Raises:
        ValueError: неизвестная сложность или неположительное число вопросов.
    """
    shares = MIX_SHARES.get(difficulty)
    if shares is None:
        raise ValueError(f"unknown difficulty: {difficulty!r}")
    if num_questions < 1:
        raise ValueError(f"num_questions must be >= 1, got {num_questions}")

    exact = {t: num_questions * shares[t] for t in QUESTION_TYPE_ORDER}
    counts = {t: math.floor(exact[t]) for t in QUESTION_TYPE_ORDER}

    remainder = num_questions - sum(counts.values())
    ranked = sorted(
        QUESTION_TYPE_ORDER,
        key=lambda t: (-(exact[t] - counts[t]), -TYPE_PRIORITY[t]),
    )
    for t in ranked[:remainder]:
        counts[t] += 1

    dominant = max(QUESTION_TYPE_ORDER, key=lambda t: (shares[t], TYPE_PRIORITY[t]))
    if counts[dominant] == 0:
        donor = max(QUESTION_TYPE_ORDER, key=lambda t: (counts[t], TYPE_PRIORITY[t]))
        if counts[donor] > 0:
            counts[donor] -= 1
            counts[dominant] += 1

    return counts


def spread_types(counts: dict[str, int]) -> list[str]:
    """Разложить типы по вопросам так, чтобы они чередувались.

    Метод Д'Хондта: на каждое место отдаётся тип с наибольшим частным
    count/номер, где count — ВСЕГО вопросов этого типа, а номер — какое по
    счёту место этого типа мы сейчас раздаём. Блок «сначала 10 single, потом
    10 open» читается тяжелее, чем чередование, а вопросов по типам — ровно
    столько же.

    При равенстве частных побеждает тип, который в QUESTION_TYPE_ORDER стоит
    раньше (single_choice → multi_choice → open_answer): раскладка ТИПОВ
    детерминирована — один и тот же набор вопросов всегда разложится по типам
    одинаково. Порядок ТЕМ, наоборот, перемешивается при каждом запуске
    (`interleave_topics`): заказчик просит, чтобы повторный тест по тому же
    материалу отличался от предыдущего.

    Returns:
        Список длиной sum(counts) с типами вопросов.
    """
    given = {t: 0 for t in QUESTION_TYPE_ORDER}
    order: list[str] = []
    for _ in range(sum(counts.values())):
        best_type: str | None = None
        best_quotient = -1.0
        for t in QUESTION_TYPE_ORDER:
            if given[t] >= counts.get(t, 0):
                continue
            seat = given[t] + 1
            quotient = counts[t] / seat
            if quotient > best_quotient:
                best_quotient = quotient
                best_type = t
        if best_type is None:
            break
        given[best_type] += 1
        order.append(best_type)
    return order


def interleave_topics(topics: list[str], rng: random.Random | None = None) -> list[str]:
    """Перемешать темы так, чтобы соседние темы НЕ совпадали.

    Тема «Сортировка» × 4 подряд читается как один развёрнутый вопрос — плохо.
    Поэтому список тем (длиной N, темы повторяются: по одной строке на вопрос)
    переставляется так, чтобы рядом стояли разные темы.

    Перемешивание СЛУЧАЙНОЕ и разное при каждом запуске: заказчик просит, чтобы
    повторный тест по тому же материалу давал другие вопросы и, возможно, по
    другим темам. Детерминированной остаётся только раскладка ТИПОВ вопросов
    (`spread_types`), а не порядок тем.

    Алгоритм — жадная раскладка по остатку (max-heap):

      - каждый раз берётся тема, которой осталось больше всего неиспользованных
        вхождений;
      - если она совпадает с предыдущей поставленной, она откладывается, а
        вместо неё берётся следующая по частоте (отложенная вернётся в очередь);
      - раскладка корректна всегда, когда это возможно в принципе: если одна
        тема занимает больше половины списка, соседних различий не существует,
        и остаётся лучшее из возможного.

    Args:
        topics: список тем (может содержать повторы — это норма).
        rng: генератор случайных чисел; по умолчанию новый `random.Random()`,
             то есть каждый вызов даёт свою перестановку. В тестах можно
             зафиксировать seed.

    Returns:
        Перестановка `topics` той же длины.
    """
    if not topics:
        return []
    rng = rng or random.Random()

    n = len(topics)
    counts: dict[str, int] = {}
    for topic in topics:
        counts[topic] = counts.get(topic, 0) + 1

    if len(counts) < 2:
        # Все темы одинаковые — переставлять нечего.
        return list(topics)

    # Куча: (-остаток, порядковый номер, тема). Отрицательный остаток — чтобы
    # max-heap доставал тему с наибольшим числом неиспользованных вхождений.
    items = list(counts.items())
    rng.shuffle(items)  # при равных остатках выбор случайный — отсюда разнобой
    heap: list[tuple[int, int, str]] = [
        (-count, idx, topic) for idx, (topic, count) in enumerate(items)
    ]
    heapq.heapify(heap)

    result: list[str] = []
    last: str | None = None
    while len(result) < n and heap:
        neg, idx, topic = heapq.heappop(heap)
        if topic == last and heap:
            # Совпало с предыдущей темой — откладываем её и берём следующую.
            neg2, idx2, topic2 = heapq.heappop(heap)
            result.append(topic2)
            last = topic2
            neg2 += 1
            if neg2 < 0:
                heapq.heappush(heap, (neg2, idx2, topic2))
            heapq.heappush(heap, (neg, idx, topic))
            continue
        result.append(topic)
        last = topic
        neg += 1
        if neg < 0:
            heapq.heappush(heap, (neg, idx, topic))

    # На случай неучтённого остатка (не должно случаться) — дополняем.
    if len(result) < n:
        result.extend(topics[: n - len(result)])
    return result


def _count_types(questions: list[TestQuestion]) -> dict[str, int]:
    counts = {t: 0 for t in QUESTION_TYPE_ORDER}
    for q in questions:
        if q.type_question in counts:
            counts[q.type_question] += 1
    return counts


# Лестница деградации типов: если содержательного вопроса типа не выходит,
# берём следующий тип — от открытого к закрытому.
TYPE_LADDER: tuple[str, ...] = ("open_answer", "multi_choice", "single_choice")


def _mix_state(want: dict[str, int], got: dict[str, int]) -> str:
    """Классифицировать расхождение микса: exact | degraded | wrong.

    `exact` — микс сошёлся ровно (`got == want`).

    `degraded` — расхождение объясняется ТОЛЬКО сдвигом вниз по лестнице
    open_answer → multi_choice → single_choice: не хватило `d1` открытых
    вопросов, и `d2` из них не удалось закрыть как multi_choice, поэтому

        got[open]   = want[open]   − d1
        got[multi]  = want[multi]  + d1 − d2
        got[single] = want[single] + d2

    при d1, d2 ≥ 0. Первое неравенство ниже даёт d1 ≥ 0, второе — d2 ≥ 0
    (суммы по типам у обоих наборов равны N, поэтому третье условие из второго
    следует само). Именно поэтому условие именно такое, а не «любая
    терпимость к расхождениям»: принять можно ровно те случаи, где недобор
    открытых ушёл ВНИЗ по лестнице, а не «куда попало». Модель, навыдумавшая
    больше open_answer, чем просили, — это сбой модели, а не «материал не
    тянет», и такой микс не принимается.

    `wrong` — всё остальное: расхождение не укладывается в сдвиг по лестнице.
    """
    if got == want:
        return "exact"
    want_open = want.get("open_answer", 0)
    got_open = got.get("open_answer", 0)
    want_open_multi = want_open + want.get("multi_choice", 0)
    got_open_multi = got_open + got.get("multi_choice", 0)
    if got_open <= want_open and got_open_multi <= want_open_multi:
        return "degraded"
    return "wrong"


def _mix_log_detail(want: dict[str, int], got: dict[str, int]) -> str:
    """Человекочитаемое описание деградации: «тип → сколько стало»."""
    parts = [
        f"{t} {want.get(t, 0)} → {got.get(t, 0)}"
        for t in TYPE_LADDER
    ]
    return ", ".join(parts)


def _correct_positions(
    questions: list[TestQuestion],
) -> dict[tuple[str, int], dict[int, int]]:
    """Распределение позиций правильных ответов по группам вопросов.

    Группа — пара (тип вопроса, число вариантов): считаются они по
    отдельности, потому что позиции в вопросах с разным числом вариантов —
    разные пространства (в вопросе с 3 вариантами позиции 3 не существует).
    Поэтому и в логе они сведены по группам: если свести по типу, сумма по
    группам с разным числом вариантов выглядит неровной, и читатель решит,
    что перестановка сломалась.

    Счётчики по группам НЕ равны: перестановка случайная, а не выровненная,
    поэтому числа скачут. Это ожидаемо — видно лишь, что перекос «правильный
    ответ всегда первый» ушёл: правильный вариант больше не стоит на одной
    позиции чаще, чем на остальных. Тексты вопросов в лог не попадают —
    только индексы и их счётчики.
    """
    positions: dict[tuple[str, int], dict[int, int]] = {}
    for q in questions:
        if q.type_question == "single_choice":
            idx = q.answer_key.get("correct_index")
            if isinstance(idx, int) and not isinstance(idx, bool):
                bucket = positions.setdefault((q.type_question, len(q.options)), {})
                bucket[idx] = bucket.get(idx, 0) + 1
        elif q.type_question == "multi_choice":
            bucket = positions.setdefault((q.type_question, len(q.options)), {})
            for idx in q.correct_indexes():
                bucket[idx] = bucket.get(idx, 0) + 1
    return positions


def _plan_lines(
    types: list[str],
    topics: list[str] | None,
    facts: list[Fact] | None = None,
) -> str:
    """Строки плана для промпта: номер, тип, тема, опорный факт.

    Факт — только на map-пути (материал больше контекста): там план собран из
    фактов, выписанных по всему документу, и вопрос строй именно по факту.
    Блок в скобках — метка блока-источника: на неё вопрос и ссылается в
    `source_chunk_ref`.
    """
    lines: list[str] = []
    for i, qtype in enumerate(types, start=1):
        topic = topics[i - 1] if topics and i - 1 < len(topics) else None
        fact = facts[i - 1] if facts and i - 1 < len(facts) else None
        head = f"{i}. [{qtype}]"
        if topic:
            head += f" тема: «{topic}»"
        if fact is not None:
            head += f" | факт: {fact.text} (блок {fact.chunk_ref})"
        lines.append(head)
    return "\n".join(lines)


def _example_questions(
    types: list[str],
    topics: list[str] | None,
) -> list[dict]:
    """Пример JSON-вопросов по одному на каждый тип, который есть в тесте.

    Пример берём из самого плана: у первого вопроса с таким типом — его id и
    его тема. Иначе пример противоречил бы плану (в старой версии он показывал
    id 1 и 2 с типами, не совпадающими с реальным порядком вопросов, и модель
    читала это как два разных требования).

    Типов без вопросов в примере нет — иначе модель нарисует лишние.
    """
    examples: list[dict] = []
    seen: set[str] = set()
    for i, qtype in enumerate(types):
        if qtype in seen:
            continue
        seen.add(qtype)
        qid = i + 1
        topic = topics[i] if topics and i < len(topics) else None
        text = f"<текст вопроса по теме «{topic}»>" if topic else "<текст вопроса>"

        if qtype == "single_choice":
            examples.append({
                "id": qid,
                "type_question": "single_choice",
                "options": ["<вариант A>", "<вариант B>", "<вариант C>", "<вариант D>"],
                "text": text,
                "answer_key": {"correct_index": 1, "explanation": "<короткое объяснение>"},
                "key_points": [],
                "source_chunk_ref": "<метка блока>",
            })
        elif qtype == "multi_choice":
            examples.append({
                "id": qid,
                "type_question": "multi_choice",
                "options": [
                    "<вариант A>", "<вариант B>", "<вариант C>",
                    "<вариант D>", "<вариант E>",
                ],
                "text": text,
                "answer_key": {"correct_indexes": [0, 2], "explanation": "<короткое объяснение>"},
                "key_points": [],
                "source_chunk_ref": "<метка блока>",
            })
        else:
            examples.append({
                "id": qid,
                "type_question": "open_answer",
                "options": [],
                "text": text,
                "answer_key": {
                    "reference_answer": "<полный эталонный ответ>",
                    "explanation": "<короткое объяснение>",
                },
                "key_points": ["<опорный пункт 1>", "<опорный пункт 2>"],
                "source_chunk_ref": "<метка блока>",
            })
    return examples


def _system_prompt(
    num_questions: int,
    difficulty: str,
    types: list[str],
    topics: list[str] | None,
    facts: list[Fact] | None = None,
) -> str:
    difficulty_text = _DIFFICULTY_TEXT.get(difficulty, "")
    example = {
        "title": "<название теста, до 80 символов>",
        "questions": _example_questions(types, topics),
    }
    plan_head = (
        f"Вопросов ровно {num_questions}. У каждого вопроса своя тема и свой опорный факт — "
        f"не меняй тему, не добавляй вопросов сверх плана. "
        f"Вопрос строй по своему факту, а source_chunk_ref укажи на блок из скобок."
        if facts
        else (
            f"Вопросов ровно {num_questions}. У каждого вопроса своя тема — "
            f"не меняй тему, не добавляй вопросов сверх плана."
        )
    )
    return f"""\
Ты — преподаватель, составляющий тест по учебным материалам.

=== ПЛАН ТЕСТА ===
{plan_head}

{_plan_lines(types, topics, facts)}

=== ЧТО ЭТО ЗА ТИПЫ ===
- single_choice: 4 варианта ответа, правильный РОВНО ОДИН, его индекс 0..3 → \
answer_key.correct_index.
- multi_choice: 4-5 вариантов ответа, правильных РОВНО 2 или 3, их индексы по \
возрастанию → answer_key.correct_indexes.
- open_answer: вариантов нет (options=[]), полный эталонный ответ → \
answer_key.reference_answer.

У ЛЮБОГО вопроса не больше {MAX_OPTIONS} вариантов ответа (options). Шесть и больше — брак: \
такой вопрос не примут, придётся переделывать. Лучше 4-5 коротких, но осмысленных вариантов, \
чем шесть с «водой».

=== СЛОЖНОСТЬ: {difficulty} ===
{difficulty_text}
Сложность задаёт ГЛУБИНУ вопроса внутри его типа, а не сам тип. Если материал не позволяет \
спросить на полную глубину — сформулируй проще.

=== ЧТО НЕ ЯВЛЯЕТСЯ МАТЕРИАЛОМ ===
Материал может содержать служебный текст: шапки писем и приказов, реквизиты
(«МИНИСТЕРСТВО …», «Тел.: …»), номера страниц, разделители («===», «---»), оглавление с
точечными лидерами («Введение …… 5»), подписи к рисункам без пояснений, служебные пометки
(«(1 row)»), повторяющиеся колонтитулы. Это НЕ содержание предмета.
- Не задавай вопросов про служебный текст: в каком ведомстве выдан документ, кто его
  подписал, какая страница идёт следом, что написано в оглавлении, сколько строк в таблице.
- Не бери из служебного блока НИ ОДНОГО факта и не используй его ни как тему, ни как
  вариант ответа.
- Если блок целиком служебный — пропусти его и возьми другой: у вопроса обязателен
  блок-источник с содержательным текстом (source_chunk_ref).
- Материал — это содержание предмета: определения, формулы, правила, свойства, примеры,
  классификации. Всё, что к предмету отношения не имеет, — не материал.

=== ТРЕБОВАНИЯ К КАЖДОМУ ВОПРОСУ ===
1. Только по материалу. Не придумывай фактов, которых нет в тексте.
2. Вопросы не повторяются: каждый — про свою тему из плана.
3. Один вопрос — одна мысль. В single_choice не должно быть двух верных вариантов.
4. Формулировка на русском, без отсылок к «лекции», «слайду», «документу»: вопрос должен \
читаться как самостоятельный.
5. Варианты ответа — в одну грамматическую форму и сопоставимой длины; правильный вариант \
не выделяется ни длиной, ни формулировкой. Вариантов — не больше {MAX_OPTIONS}.
6. В multi_choice отметь ровно 2 или 3 правильных варианта — не один и не все.
7. open_answer: ответ — 1-3 предложения (не одно слово, не список из десяти пунктов); \
reference_answer — полный эталон.
8. id у вопросов — подряд 1..{num_questions}.
9. answer_key.explanation — короткое объяснение правильного ответа, ОДНО предложение. \
Обязательно для каждого типа вопроса.
10. key_points — для open_answer это 2-4 опорных пункта, по которым ответ студента будут \
сверять; для single_choice и multi_choice — пустой массив [].
11. source_chunk_ref — метка блока, из которого взят вопрос, РОВНО как она помечена в \
тексте материала (например «C7»). Метка стоит в квадратных скобках в начале блока. \
Поле обязательное: null не допускается — у каждого вопроса есть блок-источник. \
В сам текст вопроса метку не вставляй.
12. Порядок вопросов в ответе — ровно как в плане. Темы в плане идут вперемешку, чтобы
    вопросы по одной теме не стояли рядом: тему вопроса не меняй, но и не собирай
    однотипные вопросы в кучу.
13. Правильный вариант не привязывай к позиции — он должен выглядеть так же, как \
остальные. В answer_key.explanation не называй вариант буквой или номером \
(«вариант Б», «третий вариант»): объясняй смысл ответа.
14. Если из материала не получается содержательный вопрос заданного типа — замени его \
на вопрос следующего типа по лестнице open_answer → multi_choice → single_choice. \
Лучше закрытый вопрос по сути, чем пустой открытый. Тип из плана — подсказка, \
а не жёсткий контракт.

=== ФОРМАТ ОТВЕТА ===
{json.dumps(example, ensure_ascii=False, indent=2)}
Никакого текста до или после JSON. Никаких ```-обёрток. Один объект, начинается с {{ и \
заканчивается }}.
"""


def _question_schema(
    num_questions: int,
    counts: dict[str, int],
    chunk_refs: list[str],
) -> dict[str, Any]:
    """JSON Schema ответа LLM: объект test с массивом questions.

    Схема — не украшение, а способ убрать целый класс поломок: на свободном
    json_object модель отдаёт `{}`, дублирует ключи и обрывает ответ по лимиту
    токенов. Ограничения ниже делают часть ошибок структурно невозможными:
      - ровно num_questions вопросов (minItems/maxItems);
      - у single_choice обязателен answer_key.correct_index, у multi_choice —
        answer_key.correct_indexes (2-3 штуки), у open_answer —
        answer_key.reference_answer;
      - answer_key.explanation обязателен у всех типов;
      - key_points — массив строк: 2-4 критерия у open_answer, пустой у
        закрытых типов;
      - options у open_answer — пустой массив;
      - source_chunk_ref — только из списка реальных меток блоков (enum).
        null в enum'е НЕДОПУСТИМ: у вопроса всегда есть блок-источник, а
        разрешение «не ссылаться» превращалось в то, что модель писала null
        во все вопросы подряд и привязка терялась целиком.
    Соотношение типов схема не выражает (нужен порядок вопросов) — его по-прежнему
    проверяет генератор и при несовпадении просит переделать.
    """
    # Метки блоков, которые реально попали в контекст. Модель выбирает из
    # этого списка — UUID'ы она всё равно не выдумает.
    ref_enum: list[Any] = list(chunk_refs)

    branches: list[dict[str, Any]] = []

    if counts.get("single_choice"):
        branches.append({
            "type": "object",
            "additionalProperties": False,
            "required": ["id", "type_question", "options", "text", "answer_key",
                         "key_points", "source_chunk_ref"],
            "properties": {
                "id": {"type": "integer", "minimum": 1, "maximum": num_questions},
                "type_question": {"enum": ["single_choice"]},
                "options": {"type": "array", "minItems": 2, "maxItems": 4, "items": {"type": "string"}},
                "text": {"type": "string"},
                "answer_key": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["correct_index", "explanation"],
                    "properties": {
                        "correct_index": {"type": "integer", "minimum": 0, "maximum": 3},
                        "explanation": {"type": "string"},
                    },
                },
                "key_points": {
                    "type": "array",
                    "maxItems": 0,
                    "items": {"type": "string"},
                },
                "source_chunk_ref": {"type": "string", "enum": ref_enum},
            },
        })

    if counts.get("multi_choice"):
        branches.append({
            "type": "object",
            "additionalProperties": False,
            "required": ["id", "type_question", "options", "text", "answer_key",
                         "key_points", "source_chunk_ref"],
            "properties": {
                "id": {"type": "integer", "minimum": 1, "maximum": num_questions},
                "type_question": {"enum": ["multi_choice"]},
                "options": {"type": "array", "minItems": 4, "maxItems": MAX_OPTIONS, "items": {"type": "string"}},
                "text": {"type": "string"},
                "answer_key": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["correct_indexes", "explanation"],
                    "properties": {
                        "correct_indexes": {
                            "type": "array",
                            "minItems": 2,
                            "maxItems": 3,
                            "items": {"type": "integer", "minimum": 0, "maximum": MAX_OPTIONS - 1},
                        },
                        "explanation": {"type": "string"},
                    },
                },
                "key_points": {
                    "type": "array",
                    "maxItems": 0,
                    "items": {"type": "string"},
                },
                "source_chunk_ref": {"type": "string", "enum": ref_enum},
            },
        })

    if counts.get("open_answer"):
        branches.append({
            "type": "object",
            "additionalProperties": False,
            "required": ["id", "type_question", "options", "text", "answer_key",
                         "key_points", "source_chunk_ref"],
            "properties": {
                "id": {"type": "integer", "minimum": 1, "maximum": num_questions},
                "type_question": {"enum": ["open_answer"]},
                "options": {"type": "array", "maxItems": 0, "items": {"type": "string"}},
                "text": {"type": "string"},
                "answer_key": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["reference_answer", "explanation"],
                    "properties": {
                        "reference_answer": {"type": "string"},
                        "explanation": {"type": "string"},
                    },
                },
                "key_points": {
                    "type": "array",
                    "minItems": 2,
                    "maxItems": 4,
                    "items": {"type": "string"},
                },
                "source_chunk_ref": {"type": "string", "enum": ref_enum},
            },
        })

    return {
        "type": "object",
        "additionalProperties": False,
        "required": ["title", "questions"],
        "properties": {
            "title": {"type": "string"},
            "questions": {
                "type": "array",
                "minItems": num_questions,
                "maxItems": num_questions,
                "items": branches[0] if len(branches) == 1 else {"anyOf": branches},
            },
        },
    }


@dataclass
class _Plan:
    """План генерации: что показываем LLM и по чему строим тест.

    `path` — "fast" (материал влезает в контекст целиком) или "map-reduce"
    (материал больше контекста: факты собраны по всему документу, а в
    контекст попали только блоки-источники этих фактов).

    `facts` — на map-пути по одному факту на вопрос (тема + блок-источник),
    на fast-пути пусто: там темы пришли из планировщика, а фактов нет.

    `pages` и `chars` — объём материала, по которому КОД посчитал размер
    теста. Заполняются обоими путями, чтобы лог был полным: видно, из какого
    объёма выросло число вопросов.
    """

    __test__ = False  # не pytest-класс

    context: list[tuple[str, list[ChunkRef]]]
    digest: str
    num_questions: int
    topics: list[str] | None
    path: str
    facts: list[Fact]
    pages: int
    chars: int


def _trim_facts(facts: list[Fact], limit: int) -> list[Fact]:
    """Оставить `limit` фактов, не сломав распределение по темам.

    Факты приходят уже перетасованными (темы чередуются), поэтому простое
    `facts[:limit]` может оставить одни темы. Обходим темы по кругу: сначала
    по одному факту каждой темы, потом по второму и так далее.
    """
    if limit >= len(facts):
        return facts
    buckets: dict[str, list[Fact]] = {}
    for fact in facts:
        buckets.setdefault(fact.topic, []).append(fact)
    out: list[Fact] = []
    while len(out) < limit:
        added = False
        for topic in list(buckets):
            if not buckets[topic]:
                continue
            out.append(buckets[topic].pop(0))
            added = True
            if len(out) == limit:
                break
        if not added:
            break
    return out


class TestGenerator:
    __test__ = False  # не pytest-класс
    def __init__(
        self,
        rag: RAGService | None = None,
        llm: LLMClient | None = None,
        rng: random.Random | None = None,
    ) -> None:
        self.rag = rag or RAGService()
        self.llm = llm or LLMClient()
        self.rng = rng or random.Random()

    # ---- сбор контекста --------------------------------------------------

    async def _plan_context(self, task: CreateTestTask) -> "_Plan":
        """Решить, как собирать контекст: целиком или через map-reduce.

        Объём материала снимается ОДНИМ вызовом `RAGService.material_volume`:
        из него берутся и число чанков (порог пути), и объём в страницах/символах
        (из него код считает размер теста). Два запроса к хранилищу были бы
        избыточны — объём и так считается целиком.

        Порог — `MAX_CONTEXT_CHUNKS` чанков на все материалы. Материал
        помещается — отдаём его целиком. Не помещается — идём через map-reduce:
        сначала факты по всему документу, потом тест по ним.
        """
        volume = await self.rag.material_volume(task.material_ids)
        pages = pages_for_material(volume.pages, volume.chars)
        if volume.chunks <= MAX_CONTEXT_CHUNKS:
            return await self._plan_from_context(task, pages, volume.chars)
        logger.info(
            f"TestGenerator: материалы — {volume.chunks} чанков "
            f"(больше {MAX_CONTEXT_CHUNKS}), идём через map-reduce"
        )
        return await self._plan_from_facts(task, pages, volume.chars)

    async def _plan_from_context(
        self, task: CreateTestTask, pages: int, chars: int,
    ) -> "_Plan":
        """Материал влезает в контекст целиком — отдаём его как есть.

        Размер теста — функция объёма материала: `questions_for_pages(pages)`.
        Планировщик (`test_planner.plan_test`) зовётся только за ТЕМАМИ — их он
        и даёт, число вопросов он не выбирает.
        """
        context = await self.rag.context_for_materials(
            task.material_ids, max_chunks_total=MAX_CONTEXT_CHUNKS,
        )
        digest = _format_digest(context)
        topics: list[str] | None = None
        if task.num_questions is None:
            num_questions = questions_for_pages(pages)
            plan = await plan_test(self.llm, digest, num_questions)
            # Темы перемешиваем: вопросы по одной теме не должны стоять рядом.
            topics = interleave_topics(plan.topics)
        else:
            num_questions = task.num_questions
        return _Plan(
            context=context,
            digest=digest,
            num_questions=num_questions,
            topics=topics,
            path="fast",
            facts=[],
            pages=pages,
            chars=chars,
        )

    async def _plan_from_facts(
        self, task: CreateTestTask, pages: int, chars: int,
    ) -> "_Plan":
        """Материал больше контекста — собираем факты по всему документу.

        Map-фаза (`test_facts.collect_facts`) разбирает ВСЕ блоки материала и
        выписывает проверяемые факты; reduce выбирает из них не больше
        `max_facts` так, чтобы темы шли по 3-4 вопроса и не стояли рядом.

        В контекст генератора попадают только блоки-источники этих фактов:
        в промпте ровно столько текста, сколько нужно, и ни блока «про
        запас». Размер теста — по объёму материала, как и на fast-пути;
        планировщик на этом пути не зовём: он смотрел бы на обрезанный контекст и
        не увидел бы материала целиком.

        Итоговый размер — `len(facts)`: фактов может оказаться меньше, чем
        положено по объёму, и добивать их нечем.
        """
        all_context = await self.rag.all_chunks_for_materials(task.material_ids)
        flat = [c for _mid, chunks in all_context for c in chunks]
        if not flat:
            raise ValueError("no context retrieved for given material_ids")
        num_questions = (
            task.num_questions
            if task.num_questions is not None
            else questions_for_pages(pages)
        )
        try:
            factset = await collect_facts(self.llm, flat, max_facts=num_questions)
        except RuntimeError as e:
            raise ValueError(f"failed to collect facts from material: {e}") from e

        facts = list(factset.facts)
        if task.num_questions is not None and task.num_questions < len(facts):
            facts = _trim_facts(facts, task.num_questions)
        if not facts:
            raise ValueError("no facts collected from material")

        used = {f.chunk_ref for f in facts}
        context = [
            (mid, [c for c in chunks if c.ref in used])
            for mid, chunks in all_context
        ]
        context = [(mid, chunks) for mid, chunks in context if chunks]
        return _Plan(
            context=context,
            digest=_format_digest(context),
            num_questions=len(facts),
            # Темы уже перемешаны в reduce-фазе (соседние темы различаются) —
            # второй раз перемешивать нельзя, иначе тема уедет от своего факта.
            topics=[f.topic for f in facts],
            path="map-reduce",
            facts=facts,
            pages=pages,
            chars=chars,
        )

    async def generate(self, task: CreateTestTask) -> Test:
        """Сгенерировать тест по task. Возвращает валидный Test или кидает ValueError.

        Raises:
            ValueError: если какие-то материалы не проиндексированы, LLM не смогла
                        дать валидный JSON, соотношение типов вопросов не совпало
                        с требуемым для этой сложности или в вопросе больше
                        MAX_OPTIONS вариантов ответа.
        """
        missing = [
            mid for mid in task.material_ids
            if not await self.rag.has_material(mid)
        ]
        if missing:
            raise ValueError(f"materials not indexed: {missing}")

        plan = await self._plan_context(task)
        if not plan.context:
            raise ValueError("no context retrieved for given material_ids")

        # Метки блоков: LLM выбирает источник вопроса из этого списка, мы
        # разворачиваем метку в настоящий chunk_id.
        chunk_refs = [c.ref for _mid, chunks in plan.context for c in chunks]
        ref_to_chunk = {c.ref: c.chunk_id for _mid, chunks in plan.context for c in chunks}

        counts = question_mix(plan.num_questions, task.difficulty)
        types = spread_types(counts)
        sys_prompt = _system_prompt(
            plan.num_questions, task.difficulty, types, plan.topics, plan.facts
        )
        base_prompt = (
            f"Название теста: {task.title}\n\n"
            f"Материалы:\n{plan.digest}\n\n"
            f"Сгенерируй тест строго в указанном JSON-формате."
        )

        logger.info(
            f"TestGenerator: pages={plan.pages} (chars={plan.chars}) → "
            f"num_questions={plan.num_questions}"
        )

        logger.info(
            f"TestGenerator: materials={task.material_ids}, path={plan.path}, "
            f"num_questions={plan.num_questions}, difficulty={task.difficulty}, "
            f"chunks={len(chunk_refs)}, "
            f"mix={counts['single_choice']} single_choice + "
            f"{counts['multi_choice']} multi_choice + "
            f"{counts['open_answer']} open_answer"
        )

        correction = ""
        for attempt in range(1, _MAX_GENERATION_ATTEMPTS + 1):
            try:
                test = await self.llm.chat_json(
                    base_prompt + correction,
                    validator=Test.from_dict,
                    system_prompt=sys_prompt,
                    max_retries=2,
                    schema=_question_schema(plan.num_questions, counts, chunk_refs),
                )
            except RuntimeError as e:
                # chat_json исчерпал попытки: LLM вернула невалидный JSON
                # или структура вопроса не прошла валидацию.
                raise ValueError(f"LLM did not return a valid test: {e}") from e

            # Подстраховка: если LLM выдала title короче, чем в задании —
            # оставляем то, что прислал пользователь.
            if not test.title or len(test.title) < 3:
                test.title = task.title

            for i, q in enumerate(test.questions):
                # На map-пути у вопроса есть свой факт, а у факта — свой
                # блок-источник. Если модель сослалась на другой блок,
                # привязываем к блоку факта: вопрос построен из факта, и
                # модель могла перепутать метку.
                expected = plan.facts[i].chunk_ref if i < len(plan.facts) else None
                if expected and (q.source_chunk_ref or "") != expected:
                    logger.warning(
                        f"TestGenerator: вопрос {i + 1} сослался на блок "
                        f"{q.source_chunk_ref!r}, а его факт — из {expected!r}; "
                        f"привязываем к блоку факта"
                    )
                    q.source_chunk_ref = expected
                # Метка блока → настоящий chunk_id. Неизвестная метка (LLM
                # ответила вне enum'а) даёт NULL — вопрос без привязки лучше,
                # чем привязка к чужому чанку.
                q.source_chunk_id = ref_to_chunk.get(q.source_chunk_ref or "")

            # Переставляем варианты ответа: LLM ставит правильный вариант на
            # одну и ту же позицию (обычно в первую), и тест можно завалить,
            # не читая материал. Перестановку делает код, а не промпт: правило
            # в промпте модель нарушает один раз — и весь тест снова
            # угадывается. Варианты и `answer_key` перемещаются вместе, так
            # что эталон остаётся самодостаточным.
            shuffle_answer_options(test.questions, rng=self.rng)
            logger.info(
                "TestGenerator: позиции правильных ответов "
                "(тип, число вариантов → счётчики позиций): {}",
                _correct_positions(test.questions),
            )

            # Разобранный JSON вопросов — целиком, на каждой попытке: так видно
            # сами вопросы и то, почему пошла вторая попытка (неверный микс).
            # Логируем ПОСЛЕ подстановки source_chunk_id — в логе должен быть
            # тот же тест, который уйдёт наружу.
            if payloads_enabled():
                logger.info(
                    "[TestGenerator] attempt {}/{} — test JSON:",
                    attempt, _MAX_GENERATION_ATTEMPTS,
                )
                logger.info(
                    "[TestGenerator] attempt {}/{} — questions: {}",
                    attempt, _MAX_GENERATION_ATTEMPTS,
                    json.dumps(test.to_dict(), ensure_ascii=False, indent=2),
                )

            got = _count_types(test.questions)
            count_ok = len(test.questions) == plan.num_questions
            # Вариантов ответа должно быть не больше MAX_OPTIONS. Обрезать их
            # нельзя: `answer_key.correct_index` после обрезки укажет на
            # другой вариант. Поэтому такой ответ — брак, его переделывают.
            over = [q for q in test.questions if len(q.options) > MAX_OPTIONS]

            # Микс: точное совпадение ИЛИ деградация вниз по лестнице
            # open_answer → multi_choice → single_choice. Деградация допустима:
            # если из материала не получается содержательный открытый вопрос,
            # его место занимает закрытый по сути. Расхождение, которое лестницей
            # не объясняется (модель навыдумала больше open_answer, чем просили) —
            # это сбой модели, а не «материал не тянет», и тест не принимается.
            state = _mix_state(counts, got)
            mix_ok = count_ok and state in ("exact", "degraded")
            if mix_ok and not over:
                if state == "degraded":
                    logger.info(
                        f"TestGenerator: микс деградирован — "
                        f"{_mix_log_detail(counts, got)} "
                        f"(материал не тянул открытые)"
                    )
                # Перенумеровываем вопросы в 1..N по порядку списка. JSON Schema
                # ограничивает `id` диапазоном 1..N, но не гарантирует ни
                # уникальность, ни порядок: модель может вернуть [1,1,3] или
                # [3,2,1]. Backend выводит `question_id = uuid5(test_id, "q:"+N)`
                # из порядкового номера, поэтому ids должны быть ровно 1..N и по
                # порядку — иначе вопросы в БД разъедутся по порядку.
                for i, q in enumerate(test.questions, start=1):
                    q.id = i
                return test

            logger.warning(
                f"TestGenerator: attempt {attempt} gave {len(test.questions)} questions "
                f"({got['single_choice']} single_choice + {got['multi_choice']} multi_choice "
                f"+ {got['open_answer']} open_answer), expected {plan.num_questions} "
                f"({counts['single_choice']} single_choice + {counts['multi_choice']} multi_choice "
                f"+ {counts['open_answer']} open_answer); "
                f"состояние микса: {state}; "
                f"вопросов с лишними вариантами: {len(over)}"
            )
            problems: list[str] = []
            if not mix_ok:
                problems.append(
                    f"{len(test.questions)} вопросов ({got['single_choice']} single_choice, "
                    f"{got['multi_choice']} multi_choice, {got['open_answer']} open_answer), "
                    f"нужно ровно {plan.num_questions}: {counts['single_choice']} single_choice, "
                    f"{counts['multi_choice']} multi_choice, {counts['open_answer']} open_answer"
                )
            if over:
                problems.append(
                    f"у вопросов {', '.join(str(q.id) for q in over)} больше {MAX_OPTIONS} "
                    f"вариантов ответа — оставь не больше {MAX_OPTIONS}"
                )
            correction = (
                "\n\nВНИМАНИЕ: предыдущий ответ был неверным — "
                + "; ".join(problems)
                + ". Сверься с планом — у каждого номера вопроса указаны его тип и тема. "
                "Пересчитай type_question и options у каждого вопроса перед отправкой. "
                "Если по плану должен быть open_answer, а содержательного открытого "
                "вопроса из материала не выходит — замени его на multi_choice, "
                "а если и это не выходит — на single_choice."
            )

        raise ValueError(
            f"LLM did not produce the required question-type mix after "
            f"{_MAX_GENERATION_ATTEMPTS} attempts: expected {counts['single_choice']} single_choice "
            f"+ {counts['multi_choice']} multi_choice + {counts['open_answer']} open_answer, "
            f"options <= {MAX_OPTIONS}. Допустима деградация вниз по лестнице "
            f"open_answer → multi_choice → single_choice"
        )


def _format_digest(per_material: list[tuple[str, list[ChunkRef]]]) -> str:
    """Склеить чанки всех материалов в один текст с разделителями.

    Каждый чанк помечен короткой меткой в квадратных скобках — по ней LLM
    ссылается на источник вопроса (`source_chunk_ref`), а мы потом разворачиваем
    метку в `chunk_id`.

    Формат:
        [Материал 15716]
        [C1] <чанк 1>

        [C2] <чанк 2>

        ---

        [Материал 87891]
        [C3] ...
    """
    parts: list[str] = []
    for mid, chunks in per_material:
        parts.append(f"[Материал {mid}]")
        parts.append("\n\n".join(f"[{c.ref}] {c.text}" for c in chunks))
    return "\n\n---\n\n".join(parts)
