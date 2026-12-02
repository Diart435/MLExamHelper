import asyncio
import json
import re
from typing import Any, Awaitable, Callable

import httpx
from openai import APIStatusError
from openai import AsyncOpenAI
from openai import BadRequestError
from loguru import logger

from app.core.config import get_settings

SYSTEM_PROMPT = (
    "Ты — ассистент для студентов, отвечающий ТОЛЬКО на основе предоставленного контекста из лекции. "
    "Правила:\n"
    "1. Отвечай ТОЛЬКО на основе текста между <context> и </context>.\n"
    "2. Если в контексте нет ответа — напиши ровно: 'В документах не нашёл информации.'\n"
    "3. Не придумывай факты, которых нет в контексте.\n"
    "4. Не упоминай 'контекст' или 'документы' в ответе — пиши как будто знаешь материал."
)

# Жёсткий лимит на размер ответа.
# Free-модели у провайдера (RouterAI) имеют per-request кредит — дефолтные
# 131 072 токена (полный max модели) превышают этот лимит. 1024 — заведомо
# достаточно для grounded RAG-ответа (≈ 4 КБ текста по-русски).
MAX_TOKENS = 1024

# Лимит побольше для генерации тестов. Замерено на deepseek/deepseek-v4.1-flash:
# 30 вопросов с открытыми ответами — ~8 900 токенов. Старые 4096 не хватало:
# ответ обрывался по finish_reason=length, и content приходил пустым (null),
# то есть задача падала без внятной причины.
MAX_TOKENS_JSON = 16384

# Бюджет для маленьких JSON-ответов (судьи: {score, feedback}, {correct_indexes, explanation}).
# Отдельный от MAX_TOKENS_JSON по измерению: провайдер (RouterAI) для free-моделей
# сверяет запрошенный max_tokens с остатком кредита на запрос — при max_tokens=16384
# приходил HTTP 402 («can only afford 4415»), а 1024 проходит. Генератору тестов
# нужен большой бюджет, судье — маленький.
MAX_TOKENS_SMALL_JSON = 1024

# Бюджет планировщика тем: 30 коротких тем — это ~1 500 токенов. Отдельный
# лимит, потому что ответ планировщика маленький, а общий MAX_TOKENS_JSON
# (16 384) на free-модели провайдера упирается в остаток кредита (HTTP 402).
MAX_TOKENS_PLAN = 2048

# Ретрай. Free-модели у провайдера (RouterAI) периодически отвечают пустым
# content или choices=None (rate-limit, перегрев провайдера и т.п.) — это
# транзиентно, поэтому пробуем ещё пару раз перед тем как сдаваться.
_MAX_RETRIES = 3
_RETRY_BACKOFF_SEC = (1.0, 2.0, 4.0)

# Формат ответа деградирует, если провайдер его не поддерживает:
# json_schema → json_object → свободный текст.
_FORMAT_DEGRADE = {"json_schema": "json_object", "json_object": "plain"}


def _summarize_error(raw: str, limit: int = 200) -> str:
    """Провайдер (RouterAI) при ошибке отдаёт портянку JSON. Сокращаем до сути."""
    s = raw.strip()
    if len(s) <= limit:
        return s
    return s[:limit] + f"... [+{len(s) - limit} chars]"


def payloads_enabled() -> bool:
    """Включены ли подробные логи payload'ов LLM (flag log_llm_payloads).

    Общий помощник для всех модулей ML: генератор, проверка, судья и воркер
    спрашивают его перед тем, как писать в лог большие тела JSON/текстов.

    Настройку читаем на каждый вызов, а не один раз при импорте: кэш
    настроек общий для процесса, а флаг может поменяться между запусками.
    """
    try:
        return bool(get_settings().log_llm_payloads)
    except Exception:
        # Настройки не прочитались (нет .env, нет ключа) — логи лишними не
        # сделаем, но и логирование не уроним.
        return False


def _dump_json(obj: Any) -> str:
    """Красивый JSON для логов (ensure_ascii=False, indent=2).

    Фолбэк на str(obj): сериализация не должна ронять логирование.
    """
    try:
        return json.dumps(obj, ensure_ascii=False, indent=2)
    except Exception:
        return str(obj)


class _TransientLLMError(RuntimeError):
    """Транзиентная ошибка LLM: пустой ответ, choices=None, сетевой сбой.
    Имеет смысл ретраить — в отличие от неверного API-ключа или 4xx от клиента.
    """


class _UnsupportedResponseFormat(RuntimeError):
    """Провайдер отверг выбранный формат ответа (например, json_schema).

    Не транзиентно: повторять тот же формат бессмысленно — надо ослабить
    требования (json_schema → json_object → свободный текст).
    """


class _LLMCreditError(RuntimeError):
    """Провайдер вернул HTTP 402 (Payment Required) — не хватило кредита.

    Не транзиентно: тот же запрос повторять бессмысленно, кредит сам не
    появится. Раньше 402 уезжал в _TransientLLMError, цикл ретраил его
    три раза и писал в лог «transient» — а это не сетевой сбой.
    """


class _LLMTruncatedError(RuntimeError):
    """Ответ обрезан провайдером по лимиту токенов (finish_reason=length).

    Не транзиентно: обрезка детерминирована лимитом max_tokens, повтор того же
    запроса обрежется в том же месте. Раньше обрезанный content уходил в
    парсер JSON и выглядел как «мусор от модели» — а на самом деле это
    нехватка бюджета.
    """


class LLMClient:
    def __init__(self, model: str | None = None) -> None:
        s = get_settings()
        self._client = AsyncOpenAI(
            api_key=s.openrouter_api_key,
            base_url=s.base_url,
            # max_retries=0: дефолт SDK (2) молча повторяет упавший запрос ещё
            # два раза, и каждый повтор — снова долгое ожидание. Ретрай-цикл
            # ниже (chat/chat_json) уже есть, он логирует и ограничен по числу
            # попыток.
            max_retries=0,
            # Таймауты httpx задаём явно, чтобы поведение не зависело от
            # дефолтов версии SDK. Это НЕ общий дедлайн запроса: read-таймаут
            # сбрасывается на каждом прочитанном байте, и при медленном
            # провайдере запрос висит бесконечно. Общий дедлайн — в
            # self._request_timeout (asyncio.wait_for в _create).
            timeout=httpx.Timeout(connect=5.0, read=600.0, write=600.0, pool=600.0),
        )
        # Явная модель важнее настройки: судьи ходят на отдельную (judge_model),
        # а генератор/планировщик/RAG — на общую LLM_MODEL.
        self._model = model or s.llm_model
        # Reasoning-эффорт уходит в extra_body: у части моделей скрытый
        # Chain-of-Thought съедает тот же max_tokens, что и сам ответ.
        self._reasoning_effort = s.llm_reasoning_effort
        # Общий дедлайн одного запроса к провайдеру (страховка от зависания).
        self._request_timeout = s.llm_request_timeout

    async def chat(self, user_message: str, system_prompt: str | None = None) -> str:
        """Один вызов LLM с ретраями на транзиентные ошибки.

        `system_prompt` переопределяет модульный SYSTEM_PROMPT (тот заточен под
        grounded-RAG). Нужен там, где системная роль другая: разбор попытки,
        оценка открытого ответа.

        На выходе — текст ответа или RuntimeError после исчерпания попыток.
        Пустой content / choices=None / сетевые сбои считаются тривиальными
        и ретраятся; всё остальное пробрасывается сразу.
        """
        last_err: Exception | None = None
        for attempt in range(1, _MAX_RETRIES + 1):
            try:
                return await self._chat_once(
                    user_message, system_prompt,
                    attempt=f"{attempt}/{_MAX_RETRIES}",
                )
            except _LLMTruncatedError:
                # Обрезка по лимиту токенов детерминирована: повтор тот же
                # запрос обрежется в том же месте. Проброс сразу.
                raise
            except _TransientLLMError as e:
                last_err = e
                if attempt >= _MAX_RETRIES:
                    break
                delay = _RETRY_BACKOFF_SEC[attempt - 1]
                logger.warning(
                    f"LLM transient (attempt {attempt}/{_MAX_RETRIES}): "
                    f"{e}. Retry in {delay}s"
                )
                await asyncio.sleep(delay)

        raise RuntimeError(
            f"LLM не ответил после {_MAX_RETRIES} попыток "
            f"(model={self._model}): {last_err}"
        )

    async def chat_json(
        self,
        user_message: str,
        *,
        validator: Callable[[dict], Any],
        system_prompt: str | None = None,
        max_retries: int = 3,
        schema: dict[str, Any] | None = None,
        max_tokens: int | None = None,
    ) -> Any:
        """JSON-вызов LLM: парсит ответ, прогоняет через `validator(data)`.

        Поведение:
          - Если передан `schema` — просим у провайдера constrained decoding
            (`response_format={"type": "json_schema"}`): модель физически не
            может вернуть мусор вроде `{}`, дублей ключей или обрезанного JSON.
            Если провайдер такой формат не поддерживает — откатываемся на
            `json_object`, потом на свободный текст.
          - Если LLM вернул текст с преамбулой или обёрнутый в ```json ... ``` —
            вытаскиваем JSON через `_extract_json_block`.
          - Парсинг или валидация упали → retry с ужесточённым system prompt
            ("верни ТОЛЬКО валидный JSON, без пояснений").
          - Возвращает результат `validator(data)`.

        `max_tokens` — бюджет ответа. None → дефолт по формату (MAX_TOKENS_JSON
        для json). Маленькие ответы (судьи) стоит просить явно: провайдер
        (RouterAI) сверяет запрошенный max_tokens с остатком кредита, и большой
        бюджет упирается в HTTP 402.

        Raises:
            RuntimeError: после исчерпания попыток (parse/validate/transient),
                а также сразу при обрезке ответа по лимиту токенов
                (finish_reason=length) — повтор там бессмыслен.
            _LLMCreditError: провайдер вернул 402 — ретраить бессмысленно,
                исключение вылетает сразу.
        """
        last_err: Exception | None = None
        fmt = "json_schema" if schema is not None else "json_object"
        for attempt in range(1, max_retries + 1):
            sys_prompt = (system_prompt or "Ты формируешь структурированный ответ строго в JSON.")
            if attempt > 1:
                sys_prompt += (
                    "\n\nВАЖНО: предыдущий ответ был невалидным. "
                    "Верни ТОЛЬКО один валидный JSON-объект без пояснений до/после."
                )

            try:
                content = await self._chat_once_raw(
                    sys_prompt, user_message, fmt=fmt, schema=schema, max_tokens=max_tokens,
                    attempt=f"{attempt}/{max_retries}",
                )
            except _UnsupportedResponseFormat as e:
                logger.info(f"chat_json: формат {fmt} не поддержан ({e}), ослабляем требования")
                fmt = _FORMAT_DEGRADE.get(fmt, "plain")
                continue
            except _LLMTruncatedError as e:
                # Обрезка по лимиту токенов — детерминирована: тот же запрос
                # обрежется в том же месте, повтор бессмыслен. Выходим сразу
                # с понятным сообщением, а не «JSON parse failed».
                logger.warning(
                    f"chat_json: ответ обрезан по лимиту токенов "
                    f"(attempt {attempt}/{max_retries}): {e}"
                )
                raise RuntimeError(
                    f"chat_json failed after {attempt} attempts (model={self._model}): "
                    f"ответ обрезан провайдером по лимиту токенов ({e})"
                ) from e
            except _TransientLLMError as e:
                last_err = e
                logger.warning(
                    f"chat_json transient (attempt {attempt}/{max_retries}): {e}"
                )
                await asyncio.sleep(_RETRY_BACKOFF_SEC[min(attempt - 1, 2)])
                continue

            json_text = _extract_json_block(content)
            try:
                data = _loads_lenient(json_text)
            except json.JSONDecodeError as e:
                last_err = e
                logger.warning(
                    f"chat_json: JSON parse failed (attempt {attempt}/{max_retries}): {e}"
                )
                continue

            try:
                return validator(data)
            except (ValueError, KeyError, TypeError) as e:
                last_err = e
                logger.warning(
                    f"chat_json: validator rejected (attempt {attempt}/{max_retries}): {e}"
                )
                continue

        raise RuntimeError(
            f"chat_json failed after {max_retries} attempts (model={self._model}): {last_err}"
        )

    async def _chat_once(
        self,
        user_message: str,
        system_prompt: str | None = None,
        attempt: str = "",
    ) -> str:
        content = await self._chat_once_raw(
            system_prompt or SYSTEM_PROMPT, user_message, fmt="plain",
            attempt=attempt,
        )
        return content

    async def _chat_once_raw(
        self,
        system_prompt: str,
        user_message: str,
        *,
        fmt: str = "plain",
        schema: dict[str, Any] | None = None,
        max_tokens: int | None = None,
        attempt: str = "",
    ) -> str:
        """Один сырой вызов.

        fmt: "plain" — свободный текст; "json_object" — любой JSON-объект;
        "json_schema" — JSON, соответствующий `schema` (constrained decoding).

        max_tokens: None → дефолт по формату (MAX_TOKENS для plain,
        MAX_TOKENS_JSON для json). Явно заданное значение важно для судьей:
        провайдер (RouterAI) сверяет max_tokens с остатком кредита и на большом
        бюджете отдаёт 402.

        attempt — метка попытки ("2/3") для логов: видно, что запрос ушёл
        повторно и с каким system prompt.

        Бросает _UnsupportedResponseFormat, если провайдер отверг формат ответа,
        _LLMCreditError на 402, _LLMTruncatedError при обрезке по лимиту
        токенов и _TransientLLMError на остальных сбоях.
        """
        if max_tokens is None:
            max_tokens = MAX_TOKENS if fmt == "plain" else MAX_TOKENS_JSON
        kwargs: dict[str, Any] = dict(
            model=self._model,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_message},
            ],
            temperature=0.2,
            max_tokens=max_tokens,
        )
        if fmt == "json_schema" and schema is not None:
            kwargs["response_format"] = {
                "type": "json_schema",
                "json_schema": {"name": "response", "strict": True, "schema": schema},
            }
        elif fmt == "json_object":
            kwargs["response_format"] = {"type": "json_object"}

        # Reasoning-эффорт уходит в extra_body: OpenAI-совместимый SDK не знает
        # про этот параметр, но провайдер его разбирает.
        effort = getattr(self, "_reasoning_effort", None)
        if effort:
            kwargs["extra_body"] = {"reasoning_effort": effort}

        # Подробные логи: владелец хочет видеть в docker logs всё, что уходит
        # в LLM. Тексты логируются как АРГУМЕНТ ("{}", значение), а не как
        # шаблон: loguru подставляет {} только по переданным аргументам, и
        # JSON с фигурными скобками в шаблоне уронил бы форматирование.
        verbose = payloads_enabled()
        if verbose:
            attempt_part = f" attempt={attempt}" if attempt else ""
            logger.info(
                f"[LLM] → model={self._model} fmt={fmt} max_tokens={max_tokens}"
                f"{attempt_part} reasoning_effort={effort}"
            )
            logger.info("[LLM] system: {}", system_prompt)
            logger.info("[LLM] user: {}", user_message)
            if fmt == "json_schema" and schema is not None:
                logger.info("[LLM] schema: {}", _dump_json(schema))

        try:
            resp = await self._create(kwargs, verbose)
        except _UnsupportedResponseFormat:
            # Провайдер отверг формат ответа — деградация формата должна
            # сработать, а не превратиться в транзиентную ошибку.
            raise
        except _TransientLLMError:
            # Уже готовая транзиентная ошибка (например, таймаут дедлайна) —
            # не переупаковываем, чтобы текст остался читаемым.
            raise
        except APIStatusError as e:
            # 402 — не хватило кредита (в openai SDK нет PaymentRequiredError,
            # поэтому сверяем status_code). Это не сетевой сбой: повторять
            # тот же запрос бессмысленно, ретрай-цикл его не ловит.
            if getattr(e, "status_code", None) == 402:
                self._log_error(verbose, "credit", e)
                raise _LLMCreditError(f"{type(e).__name__}: {e}") from e
            self._log_error(verbose, "api_status", e)
            raise _TransientLLMError(f"{type(e).__name__}: {e}") from e
        except Exception as e:
            self._log_error(verbose, "transient", e)
            raise _TransientLLMError(f"{type(e).__name__}: {e}") from e

        if not resp.choices:
            dump = _safe_dump(resp)
            self._log_error(verbose, "empty_choices", dump)
            raise _TransientLLMError(
                f"choices пуст (model={self._model}): "
                f"{_summarize_error(dump)}"
            )

        # Обрезка по лимиту токенов ловится ДО разбора content: обрезанный
        # JSON выглядит как «мусор от модели», а на самом деле это нехватка
        # бюджета токенов. Отдельное исключение, потому что повтор того же
        # запроса обрежется в том же месте.
        finish_reason = getattr(resp.choices[0], "finish_reason", None)
        if finish_reason == "length":
            dump = _safe_dump(resp)
            self._log_error(verbose, "truncated", dump)
            raise _LLMTruncatedError(
                f"ответ обрезан провайдером по лимиту токенов "
                f"(finish_reason=length, max_tokens={max_tokens}, "
                f"model={self._model}) — увеличьте бюджет или уменьшите объём задачи"
            )

        content = (resp.choices[0].message.content or "").strip()
        if not content:
            dump = _safe_dump(resp)
            self._log_error(verbose, "empty_content", dump)
            raise _TransientLLMError(
                f"пустой content (model={self._model}): "
                f"{_summarize_error(dump)}"
            )

        if verbose:
            self._log_response(resp, content)
        return content

    # ------------------------------------------------------------------
    #  Вызов провайдера
    # ------------------------------------------------------------------

    async def _create(self, kwargs: dict[str, Any], verbose: bool) -> Any:
        """Запрос к провайдеру с обработкой 400 на незнакомый параметр.

        `reasoning_effort` поддерживают не все провайдеры/модели: такой
        отвечает 400. Если провайдер отверг именно его — повторяем запрос без
        него (один раз за вызов). Остальные 400 (например, неподдерживаемый
        `response_format`) уходят дальше как _UnsupportedResponseFormat, чтобы
        деградация json_schema → json_object → plain не сломалась.

        Каждый фактический запрос (включая повтор без reasoning_effort)
        ограничен общим дедлайном self._request_timeout: провайдер может
        подливать байты минутами, и httpx-read-таймаут при этом не срабатывает
        (он сбрасывается на каждом чтении). Таймаут — транзиентная ошибка, её
        переживёт ретрай-цикл.
        """
        try:
            return await self._create_with_deadline(kwargs)
        except BadRequestError as e:
            body = str(e).lower()
            mentions_reasoning = "reasoning" in body
            if mentions_reasoning and "extra_body" in kwargs:
                self._log_error(verbose, "reasoning_effort_unsupported", e)
                logger.info(
                    "[LLM] провайдер не принял reasoning_effort — "
                    "повторяем запрос без него"
                )
                kwargs = {k: v for k, v in kwargs.items() if k != "extra_body"}
                try:
                    return await self._create_with_deadline(kwargs)
                except BadRequestError as e2:
                    # Повтор без reasoning_effort тоже отвергнут — значит
                    # провайдер не понял сам запрос (например, response_format).
                    self._log_error(verbose, "unsupported_response_format", e2)
                    raise _UnsupportedResponseFormat(f"{type(e2).__name__}: {e2}") from e2
            # 400 — провайдер не понял запрос. Чаще всего это неподдерживаемый
            # формат ответа, а не «неверный ключ»: разбираемся пониже уровнем.
            # Важно: BadRequestError — подкласс APIStatusError, поэтому эта
            # ветка должна стоять ПЕРЕД общей веткой APIStatusError.
            self._log_error(verbose, "unsupported_response_format", e)
            raise _UnsupportedResponseFormat(f"{type(e).__name__}: {e}") from e

    async def _create_with_deadline(self, kwargs: dict[str, Any]) -> Any:
        """Один запрос к провайдеру под общим дедлайном (asyncio.wait_for).

        Таймаут превращается в _TransientLLMError: провайдер мог просто
        «задуматься», повтор имеет смысл, а «зависший» ответ — нет.
        """
        timeout = getattr(self, "_request_timeout", None) or 300
        try:
            return await asyncio.wait_for(
                self._client.chat.completions.create(**kwargs),
                timeout=timeout,
            )
        except asyncio.TimeoutError as e:
            raise _TransientLLMError(
                f"LLM не ответил за {timeout} с (model={self._model})"
            ) from e

    # ------------------------------------------------------------------
    #  Подробные логи вызова LLM
    # ------------------------------------------------------------------

    def _log_error(self, verbose: bool, kind: str, detail: Any) -> None:
        """Ошибка вызова LLM: полный текст (не обрезанный до 200 символов).

        В исключение уходит сокращённый вариант (`_summarize_error`), но в
        лог — полный: по нему видно, что именно ответил провайдер.
        """
        if not verbose:
            return
        logger.error("[LLM] ✗ {}: {}", kind, detail)

    def _log_response(self, resp: Any, content: str) -> None:
        """Ответ LLM: finish_reason, usage, длина и сырой текст целиком."""
        finish_reason = None
        try:
            finish_reason = getattr(resp.choices[0], "finish_reason", None)
        except Exception:
            pass

        prompt_tokens = completion_tokens = reasoning_tokens = None
        usage = getattr(resp, "usage", None)
        if usage is not None:
            prompt_tokens = getattr(usage, "prompt_tokens", None)
            completion_tokens = getattr(usage, "completion_tokens", None)
            # completion_tokens_details есть не у всех провайдеров — тогда None.
            details = getattr(usage, "completion_tokens_details", None)
            if details is not None:
                reasoning_tokens = getattr(details, "reasoning_tokens", None)

        logger.info(
            "[LLM] ← finish_reason={} prompt_tokens={} completion_tokens={} "
            "reasoning_tokens={} chars={}",
            finish_reason,
            prompt_tokens,
            completion_tokens,
            reasoning_tokens,
            len(content),
        )
        logger.info("[LLM] response: {}", content)


def _extract_json_block(s: str) -> str:
    """Достать JSON-объект из ответа LLM.

    LLM любит оборачивать ответ в ```json ... ``` или писать пояснения
    до/после. Эта функция вытаскивает:
      1) ```json { ... } ``` или ``` { ... } ``` (если есть)
      2) иначе — первый `{` ... последний `}` (если оба есть)
      3) иначе — как есть
    """
    s = s.strip()
    m = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", s, re.DOTALL)
    if m:
        return m.group(1)
    start = s.find("{")
    end = s.rfind("}")
    if start >= 0 and end > start:
        return s[start:end + 1]
    return s


def _merge_pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    """Слить объект, в котором один и тот же ключ встретился дважды.

    Приоритет у второго вхождения (как при обычном переопределении), но ключи,
    которых во втором нет, сохраняются: {"a":{"x":1}} + {"a":{"y":2}} →
    {"a":{"x":1,"y":2}}.
    """
    merged: dict[str, Any] = {}
    for key, value in pairs:
        if key in merged and isinstance(merged[key], dict) and isinstance(value, dict):
            merged[key] = {**merged[key], **value}
        else:
            merged[key] = value
    return merged


def _loads_lenient(text: str) -> Any:
    """json.loads, терпимый к дублирующимся ключам.

    LLM на свободном json_object иногда отдаёт один и тот же ключ дважды —
    например "answer_key" с explanation и без. Строгий JSON такое отвергает, а
    терять данные нельзя, поэтому дубли сливаются, а не роняют ответ.
    """
    return json.loads(text, object_pairs_hook=_merge_pairs)


def _safe_dump(resp) -> str:
    """model_dump_json() иногда падает на экзотике — fallback на str()."""
    try:
        return resp.model_dump_json()
    except Exception:
        return str(resp)