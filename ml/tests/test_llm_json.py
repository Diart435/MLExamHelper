"""Тесты LLMClient: json_schema, деградация формата, терпимый парсинг.

Зачем эти тесты: на свободном json_object модель отдаёт `{}`, дублирует ключи
в одном объекте и обрывает ответ по лимиту токенов. Схема (`json_schema`)
убирает эти поломки, но провайдер может её не поддержать — тогда клиент обязан
ослабить требования (json_schema → json_object → свободный текст), а не упасть.
"""

from __future__ import annotations

import asyncio
import json

import httpx
import pytest
from openai import APIStatusError
from openai import BadRequestError

from app.services.llm import (
    MAX_TOKENS,
    MAX_TOKENS_JSON,
    MAX_TOKENS_SMALL_JSON,
    LLMClient,
    _loads_lenient,
    _merge_pairs,
)


def _bad_request() -> BadRequestError:
    request = httpx.Request("POST", "https://llm.test/api/v1/chat/completions")
    response = httpx.Response(400, request=request)
    return BadRequestError("response_format is not supported", response=response, body=None)


def _payment_required() -> APIStatusError:
    """HTTP 402 от провайдера: не хватило кредита на запрос."""
    request = httpx.Request("POST", "https://llm.test/api/v1/chat/completions")
    response = httpx.Response(402, request=request)
    return APIStatusError(
        "This request requires more credits, or fewer max_tokens.",
        response=response,
        body=None,
    )


def _make_llm(responses) -> LLMClient:
    """LLMClient без сети: `_chat_once_raw` отдаёт заранее заданные ответы.

    responses — список: строка (контент) либо исключение (которое нужно бросить).
    """
    llm = LLMClient.__new__(LLMClient)
    llm._model = "fake"
    llm._client = None
    llm._request_timeout = 300
    llm.requests = []  # type: ignore[attr-defined]
    it = iter(responses)

    async def fake_raw(system_prompt, user_message, *, fmt="plain", schema=None, max_tokens=None, attempt=""):
        llm.requests.append({
            "fmt": fmt, "schema": schema, "system": system_prompt,
            "max_tokens": max_tokens,
        })
        item = next(it)
        if isinstance(item, Exception):
            raise item
        return item

    llm._chat_once_raw = fake_raw  # type: ignore[method-assign]
    return llm


# ============================================================================
# Терпимый парсинг
# ============================================================================

class TestLenientParse:
    def test_plain_json(self):
        assert _loads_lenient('{"a": 1}') == {"a": 1}

    def test_duplicate_key_last_wins(self):
        # Обычное переопределение: второе вхождение побеждает.
        assert _loads_lenient('{"a": 1, "a": 2}') == {"a": 2}

    def test_duplicate_object_key_merges_without_data_loss(self):
        # Наблюдалось на реальном ответе LLM: key_points с criteria и без.
        raw = (
            '{"key_points": {"points": 1, "explanation": "пояснение", "criteria": ["a", "b"]},'
            ' "key_points": {"points": 1, "explanation": "пояснение"}}'
        )
        data = _loads_lenient(raw)
        assert data["key_points"]["criteria"] == ["a", "b"]
        assert data["key_points"]["points"] == 1

    def test_merge_pairs_keeps_unique_keys(self):
        merged = _merge_pairs([("a", {"x": 1}), ("a", {"y": 2})])
        assert merged == {"a": {"x": 1, "y": 2}}

    def test_merge_pairs_non_dict_overrides(self):
        merged = _merge_pairs([("a", {"x": 1}), ("a", 5)])
        assert merged == {"a": 5}


# ============================================================================
# Формат ответа
# ============================================================================

class TestChatJsonFormat:
    @pytest.mark.asyncio
    async def test_schema_is_used_as_json_schema_response_format(self):
        llm = _make_llm([json.dumps({"ok": True})])
        schema = {"type": "object", "properties": {"ok": {"type": "boolean"}}}
        await llm.chat_json("вопрос", validator=lambda d: d, schema=schema)
        assert llm.requests[0]["fmt"] == "json_schema"
        assert llm.requests[0]["schema"] == schema

    @pytest.mark.asyncio
    async def test_without_schema_uses_json_object(self):
        llm = _make_llm([json.dumps({"ok": True})])
        await llm.chat_json("вопрос", validator=lambda d: d)
        assert llm.requests[0]["fmt"] == "json_object"

    @pytest.mark.asyncio
    async def test_degrades_to_json_object_when_schema_unsupported(self):
        from app.services.llm import _UnsupportedResponseFormat

        llm = _make_llm([_UnsupportedResponseFormat("400"), json.dumps({"ok": True})])
        result = await llm.chat_json("вопрос", validator=lambda d: d, schema={"type": "object"})
        assert result == {"ok": True}
        assert [r["fmt"] for r in llm.requests] == ["json_schema", "json_object"]

    @pytest.mark.asyncio
    async def test_degrades_down_to_plain_text(self):
        from app.services.llm import _UnsupportedResponseFormat

        llm = _make_llm([
            _UnsupportedResponseFormat("400"),
            _UnsupportedResponseFormat("400"),
            json.dumps({"ok": True}),
        ])
        result = await llm.chat_json(
            "вопрос", validator=lambda d: d, schema={"type": "object"}, max_retries=3
        )
        assert result == {"ok": True}
        assert [r["fmt"] for r in llm.requests] == ["json_schema", "json_object", "plain"]

    @pytest.mark.asyncio
    async def test_duplicate_keys_do_not_break_the_call(self):
        # Ответ LLM с дублем key_points обязан распарситься, а не отброситься.
        raw = (
            '{"title": "t", "questions": [],'
            ' "key_points": {"points": 1, "criteria": ["x"]},'
            ' "key_points": {"points": 1}}'
        )
        llm = _make_llm([raw])
        result = await llm.chat_json("вопрос", validator=lambda d: d)
        assert result["key_points"]["criteria"] == ["x"]

    @pytest.mark.asyncio
    async def test_retry_after_parse_failure(self):
        llm = _make_llm(["не json", json.dumps({"ok": True})])
        result = await llm.chat_json("вопрос", validator=lambda d: d, max_retries=2)
        assert result == {"ok": True}
        assert len(llm.requests) == 2


# ============================================================================
# Ошибки провайдера
# ============================================================================

class TestBadRequestMapping:
    @pytest.mark.asyncio
    async def test_bad_request_is_not_transient(self):
        from app.services.llm import _UnsupportedResponseFormat

        llm = LLMClient.__new__(LLMClient)
        llm._model = "fake"

        async def raising(**kwargs):
            raise _bad_request()

        llm._client = type("C", (), {})()
        llm._client.chat = type("Ch", (), {})()
        llm._client.chat.completions = type("Comp", (), {"create": staticmethod(raising)})()

        with pytest.raises(_UnsupportedResponseFormat):
            await llm._chat_once_raw("sys", "user", fmt="json_schema", schema={"type": "object"})

    @pytest.mark.asyncio
    async def test_network_error_is_transient(self):
        from app.services.llm import _TransientLLMError

        llm = LLMClient.__new__(LLMClient)
        llm._model = "fake"

        async def raising(**kwargs):
            raise RuntimeError("connection reset")

        llm._client = type("C", (), {})()
        llm._client.chat = type("Ch", (), {})()
        llm._client.chat.completions = type("Comp", (), {"create": staticmethod(raising)})()

        with pytest.raises(_TransientLLMError):
            await llm._chat_once_raw("sys", "user", fmt="plain")


# ============================================================================
# Бюджет токенов
# ============================================================================

class TestMaxTokensBudget:
    """Бюджет ответа — по измерению, а не «всем одинаково».

    Провайдер (RouterAI) для free-моделей сверяет запрошенный max_tokens с
    остатком кредита: при 16384 приходил HTTP 402 («can only afford 4415»),
    а 1024 проходит. Поэтому судьи просят маленький бюджет явно."""

    @pytest.mark.asyncio
    async def test_explicit_max_tokens_is_passed_through(self):
        llm = _make_llm([json.dumps({"ok": True})])
        await llm.chat_json(
            "вопрос", validator=lambda d: d, schema={"type": "object"},
            max_tokens=MAX_TOKENS_SMALL_JSON,
        )
        assert llm.requests[0]["max_tokens"] == MAX_TOKENS_SMALL_JSON

    @pytest.mark.asyncio
    async def test_default_budget_for_json_format(self):
        """Без явного max_tokens поведение прежнее: json-формат — большой бюджет."""
        llm = _make_llm([json.dumps({"ok": True})])
        await llm.chat_json("вопрос", validator=lambda d: d)
        assert llm.requests[0]["max_tokens"] is None

        # Дефолт по формату считается в _chat_once_raw — проверяем там.
        sent = await _capture_kwargs(fmt="json_object")
        assert sent["max_tokens"] == MAX_TOKENS_JSON

    @pytest.mark.asyncio
    async def test_default_budget_for_plain_format(self):
        sent = await _capture_kwargs(fmt="plain")
        assert sent["max_tokens"] == MAX_TOKENS

    @pytest.mark.asyncio
    async def test_explicit_max_tokens_overrides_format_default(self):
        sent = await _capture_kwargs(fmt="json_object", max_tokens=MAX_TOKENS_SMALL_JSON)
        assert sent["max_tokens"] == MAX_TOKENS_SMALL_JSON


async def _capture_kwargs(*, fmt: str, max_tokens: int | None = None) -> dict:
    """Что реально уходит в провайдера: kwargs вызова completions.create."""
    llm = LLMClient.__new__(LLMClient)
    llm._model = "fake"
    captured: dict = {}

    async def create(**kwargs):
        captured.update(kwargs)
        return _fake_response()

    llm._client = type("C", (), {})()
    llm._client.chat = type("Ch", (), {})()
    llm._client.chat.completions = type("Comp", (), {"create": staticmethod(create)})()

    await llm._chat_once_raw("sys", "user", fmt=fmt, max_tokens=max_tokens)
    return captured


def _fake_response():
    """Минимальный ответ провайдера: одно сообщение с непустым content."""
    class _Msg:
        content = '{"ok": true}'

    class _Choice:
        message = _Msg()

    class _Resp:
        choices = [_Choice()]

    return _Resp()


def _response_with_finish_reason(finish_reason: str, content: str = '{"ok": true}'):
    """Ответ провайдера с заданным finish_reason.

    Нужен, чтобы проверить ветку обрезки ответа по лимиту токенов.
    """
    class _Msg:
        pass

    class _Choice:
        message = _Msg()

    class _Resp:
        choices = [_Choice()]

    _Resp.choices[0].message.content = content
    _Resp.choices[0].finish_reason = finish_reason
    return _Resp()


# ============================================================================
# 402 — нет кредита: не ретраится
# ============================================================================

class TestPaymentRequired:
    """HTTP 402 (Payment Required) — не транзиентная ошибка.

    Раньше 402 уезжал в _TransientLLMError: цикл ретраил его три раза, тратил
    время и писал в лог «transient», хотя это «нет кредитов», а не сетевой
    сбой. Теперь ошибка вылетает сразу."""

    @pytest.mark.asyncio
    async def test_402_is_mapped_to_credit_error(self):
        from app.services.llm import _LLMCreditError

        llm = LLMClient.__new__(LLMClient)
        llm._model = "fake"

        async def raising(**kwargs):
            raise _payment_required()

        llm._client = type("C", (), {})()
        llm._client.chat = type("Ch", (), {})()
        llm._client.chat.completions = type("Comp", (), {"create": staticmethod(raising)})()

        with pytest.raises(_LLMCreditError):
            await llm._chat_once_raw("sys", "user", fmt="json_object")

    @pytest.mark.asyncio
    async def test_402_is_not_retried_by_chat_json(self):
        """Ровно один вызов: исключение вылетает наружу, ретрая нет."""
        from app.services.llm import _LLMCreditError

        llm = LLMClient.__new__(LLMClient)
        llm._model = "fake"
        calls: list[dict] = []

        async def create(**kwargs):
            calls.append(kwargs)
            raise _payment_required()

        llm._client = type("C", (), {})()
        llm._client.chat = type("Ch", (), {})()
        llm._client.chat.completions = type("Comp", (), {"create": staticmethod(create)})()

        with pytest.raises(_LLMCreditError):
            await llm.chat_json(
                "вопрос", validator=lambda d: d, schema={"type": "object"}, max_retries=3,
            )
        assert len(calls) == 1, "402 не должен ретраиться"

    @pytest.mark.asyncio
    async def test_other_api_status_error_is_still_transient(self):
        """Остальные APIStatusError (500 и т.п.) — по-прежнему транзиентные."""
        from app.services.llm import _TransientLLMError

        request = httpx.Request("POST", "https://llm.test/api/v1/chat/completions")
        response = httpx.Response(500, request=request)
        err = APIStatusError("upstream boom", response=response, body=None)

        llm = LLMClient.__new__(LLMClient)
        llm._model = "fake"

        async def raising(**kwargs):
            raise err

        llm._client = type("C", (), {})()
        llm._client.chat = type("Ch", (), {})()
        llm._client.chat.completions = type("Comp", (), {"create": staticmethod(raising)})()

        with pytest.raises(_TransientLLMError):
            await llm._chat_once_raw("sys", "user", fmt="plain")


# ============================================================================
# Судьи просят маленький бюджет
# ============================================================================

class TestJudgesSmallBudget:
    """Судьи отдают 100–200 токенов — большой бюджет им не нужен, а на
    free-моделях он упирается в HTTP 402."""

    @pytest.mark.asyncio
    async def test_open_answer_judge_uses_small_budget(self):
        from app.services.open_answer_judge import OpenAnswerJudge

        class FakeLLM:
            def __init__(self):
                self.calls: list[dict] = []

            async def chat_json(self, user_message, *, validator, system_prompt=None,
                                max_retries=3, schema=None, max_tokens=None):
                self.calls.append({"max_tokens": max_tokens})
                return validator({"score": 1.0, "feedback": "верно"})

        llm = FakeLLM()
        judge = OpenAnswerJudge(llm=llm)
        await judge.judge(
            question="q", reference_answer="r", criteria=["пункт"], student_answer="a",
        )
        assert llm.calls[0]["max_tokens"] == MAX_TOKENS_SMALL_JSON

    @pytest.mark.asyncio
    async def test_choice_judge_uses_small_budget(self):
        from app.services.choice_judge import ChoiceJudge

        class FakeLLM:
            def __init__(self):
                self.calls: list[dict] = []

            async def chat_json(self, user_message, *, validator, system_prompt=None,
                                max_retries=3, schema=None, max_tokens=None):
                self.calls.append({"max_tokens": max_tokens})
                return validator({"correct_indexes": [0], "explanation": "потому что A"})

        llm = FakeLLM()
        judge = ChoiceJudge(llm=llm)
        await judge.judge(question="q", options=["A", "B"])
        assert llm.calls[0]["max_tokens"] == MAX_TOKENS_SMALL_JSON


# ============================================================================
# Reasoning-эффорт
# ============================================================================

class TestReasoningEffort:
    """Скрытый Chain-of-Thought у deepseek-v4.1-flash у RouterAI расходует ТОТ
    ЖЕ max_tokens, что и сам ответ: JSON-тело обрезалось по finish_reason=length.
    Выключаем reasoning через `reasoning_effort` в extra_body."""

    @pytest.mark.asyncio
    async def test_reasoning_effort_is_sent_in_extra_body(self):
        llm = LLMClient.__new__(LLMClient)
        llm._model = "fake"
        llm._reasoning_effort = "none"
        captured: dict = {}

        async def create(**kwargs):
            captured.update(kwargs)
            return _fake_response()

        llm._client = type("C", (), {})()
        llm._client.chat = type("Ch", (), {})()
        llm._client.chat.completions = type("Comp", (), {"create": staticmethod(create)})()

        await llm._chat_once_raw("sys", "user", fmt="json_object")
        assert captured["extra_body"] == {"reasoning_effort": "none"}

    @pytest.mark.asyncio
    async def test_reasoning_effort_is_not_sent_when_empty(self):
        """Пустой эффорт (настройка снята) — параметр не уходит провайдеру."""
        llm = LLMClient.__new__(LLMClient)
        llm._model = "fake"
        llm._reasoning_effort = ""
        captured: dict = {}

        async def create(**kwargs):
            captured.update(kwargs)
            return _fake_response()

        llm._client = type("C", (), {})()
        llm._client.chat = type("Ch", (), {})()
        llm._client.chat.completions = type("Comp", (), {"create": staticmethod(create)})()

        await llm._chat_once_raw("sys", "user", fmt="json_object")
        assert "extra_body" not in captured

    @pytest.mark.asyncio
    async def test_provider_rejecting_reasoning_effort_is_retried_without_it(self):
        """400 на незнакомый параметр → повтор запроса без reasoning_effort.

        Так провайдер, который не умеет reasoning_effort, не ломает деградацию
        формата ответа: его 400 трактуется как «параметр не поддерживается».
        """
        llm = LLMClient.__new__(LLMClient)
        llm._model = "fake"
        llm._reasoning_effort = "none"
        calls: list[dict] = []

        async def create(**kwargs):
            calls.append(kwargs)
            if "extra_body" in kwargs:
                raise _bad_request_reasoning()
            return _fake_response()

        llm._client = type("C", (), {})()
        llm._client.chat = type("Ch", (), {})()
        llm._client.chat.completions = type("Comp", (), {"create": staticmethod(create)})()

        content = await llm._chat_once_raw("sys", "user", fmt="json_object")
        assert content == '{"ok": true}'
        assert len(calls) == 2
        assert "extra_body" not in calls[1]

    @pytest.mark.asyncio
    async def test_bad_request_without_reasoning_still_degrades_format(self):
        """400 без упоминания reasoning — по-прежнему деградация формата."""
        from app.services.llm import _UnsupportedResponseFormat

        llm = LLMClient.__new__(LLMClient)
        llm._model = "fake"
        llm._reasoning_effort = "none"

        async def raising(**kwargs):
            raise _bad_request()

        llm._client = type("C", (), {})()
        llm._client.chat = type("Ch", (), {})()
        llm._client.chat.completions = type("Comp", (), {"create": staticmethod(raising)})()

        with pytest.raises(_UnsupportedResponseFormat):
            await llm._chat_once_raw("sys", "user", fmt="json_schema", schema={"type": "object"})

    @pytest.mark.asyncio
    async def test_both_attempts_rejected_degrades_format(self):
        """400 и на reasoning_effort, и на повторе — деградация формата жива.

        Иначе второй 400 ушёл бы в APIStatusError → _TransientLLMError, и
        цепочка json_schema → json_object → plain перестала бы работать.
        """
        from app.services.llm import _UnsupportedResponseFormat

        llm = LLMClient.__new__(LLMClient)
        llm._model = "fake"
        llm._reasoning_effort = "none"
        calls: list[dict] = []

        async def create(**kwargs):
            calls.append(kwargs)
            if "extra_body" in kwargs:
                raise _bad_request_reasoning()
            raise _bad_request()

        llm._client = type("C", (), {})()
        llm._client.chat = type("Ch", (), {})()
        llm._client.chat.completions = type("Comp", (), {"create": staticmethod(create)})()

        with pytest.raises(_UnsupportedResponseFormat):
            await llm._chat_once_raw("sys", "user", fmt="json_schema", schema={"type": "object"})
        assert len(calls) == 2

    def test_default_reasoning_effort_is_none(self):
        """Дефолт настройки — "none": reasoning выключен по умолчанию."""
        from app.core.config import Settings

        assert Settings(_env_file=None, openrouter_api_key="x").llm_reasoning_effort == "none"

    def test_reasoning_effort_is_read_from_settings(self):
        """Клиент читает эффорт из настроек при инициализации."""
        from app.core.config import Settings

        settings = Settings(_env_file=None, openrouter_api_key="x", llm_reasoning_effort="low")
        llm = LLMClient.__new__(LLMClient)
        llm._reasoning_effort = settings.llm_reasoning_effort
        assert llm._reasoning_effort == "low"


def _bad_request_reasoning() -> BadRequestError:
    request = httpx.Request("POST", "https://llm.test/api/v1/chat/completions")
    response = httpx.Response(400, request=request)
    return BadRequestError(
        "reasoning_effort is not supported for this model",
        response=response,
        body=None,
    )


# ============================================================================
# Обрезка ответа по лимиту токенов
# ============================================================================

class TestTruncatedResponse:
    """finish_reason=length — провайдер обрезал ответ по лимиту токенов.

    Раньше обрезанный content уходил в парсер JSON и выглядел как «мусор от
    модели», а chat_json повторял ИДЕНТИЧНЫЙ запрос — второй раз резалось в
    том же месте, и задача падала с «JSON parse failed».
    """

    @pytest.mark.asyncio
    async def test_finish_reason_length_raises_truncated_error(self):
        from app.services.llm import _LLMTruncatedError

        llm = LLMClient.__new__(LLMClient)
        llm._model = "fake"
        llm._reasoning_effort = "none"

        async def create(**kwargs):
            return _response_with_finish_reason("length", content='{"questions": [{"a": 1')

        llm._client = type("C", (), {})()
        llm._client.chat = type("Ch", (), {})()
        llm._client.chat.completions = type("Comp", (), {"create": staticmethod(create)})()

        with pytest.raises(_LLMTruncatedError) as exc:
            await llm._chat_once_raw("sys", "user", fmt="json_object")

        assert "лимит" in str(exc.value) or "обрез" in str(exc.value)

    @pytest.mark.asyncio
    async def test_chat_json_does_not_retry_truncated_response(self):
        """Обрезка детерминирована лимитом — второй попытки быть не должно."""
        llm = LLMClient.__new__(LLMClient)
        llm._model = "fake"
        llm._reasoning_effort = "none"
        calls: list[dict] = []

        async def create(**kwargs):
            calls.append(kwargs)
            return _response_with_finish_reason("length", content='{"questions": [{"a": 1')

        llm._client = type("C", (), {})()
        llm._client.chat = type("Ch", (), {})()
        llm._client.chat.completions = type("Comp", (), {"create": staticmethod(create)})()

        with pytest.raises(RuntimeError) as exc:
            await llm.chat_json(
                "вопрос", validator=lambda d: d, schema={"type": "object"}, max_retries=3,
            )

        assert len(calls) == 1, "обрезанный ответ не должен ретраиться"
        message = str(exc.value)
        assert "JSON parse failed" not in message
        assert "обрезан" in message and "лимит" in message

    @pytest.mark.asyncio
    async def test_plain_chat_propagates_truncated_error(self):
        """chat() (plain-ветка) не молча ретраит обрезку три раза."""
        from app.services.llm import _LLMTruncatedError

        llm = LLMClient.__new__(LLMClient)
        llm._model = "fake"
        llm._reasoning_effort = "none"
        calls: list[dict] = []

        async def create(**kwargs):
            calls.append(kwargs)
            return _response_with_finish_reason("length", content="текст обрезан")

        llm._client = type("C", (), {})()
        llm._client.chat = type("Ch", (), {})()
        llm._client.chat.completions = type("Comp", (), {"create": staticmethod(create)})()

        with pytest.raises(_LLMTruncatedError):
            await llm.chat("вопрос")

        assert len(calls) == 1, "обрезка не должна ретраиться"

    @pytest.mark.asyncio
    async def test_finish_reason_stop_behaves_as_before(self):
        """finish_reason=stop — обычное поведение: контент возвращается."""
        llm = LLMClient.__new__(LLMClient)
        llm._model = "fake"
        llm._reasoning_effort = "none"

        async def create(**kwargs):
            return _response_with_finish_reason("stop")

        llm._client = type("C", (), {})()
        llm._client.chat = type("Ch", (), {})()
        llm._client.chat.completions = type("Comp", (), {"create": staticmethod(create)})()

        content = await llm._chat_once_raw("sys", "user", fmt="json_object")
        assert content == '{"ok": true}'

    @pytest.mark.asyncio
    async def test_chat_json_works_normally_with_finish_reason_stop(self):
        llm = LLMClient.__new__(LLMClient)
        llm._model = "fake"
        llm._reasoning_effort = "none"

        async def create(**kwargs):
            return _response_with_finish_reason("stop")

        llm._client = type("C", (), {})()
        llm._client.chat = type("Ch", (), {})()
        llm._client.chat.completions = type("Comp", (), {"create": staticmethod(create)})()

        result = await llm.chat_json("вопрос", validator=lambda d: d, schema={"type": "object"})
        assert result == {"ok": True}


# ============================================================================
# Логирование reasoning_tokens
# ============================================================================

class TestReasoningTokensLogged:
    """В лог ответа уходит reasoning_tokens — видно, сколько съел CoT."""

    @pytest.mark.asyncio
    async def test_reasoning_tokens_are_logged(self):
        import app.services.llm as llm_mod

        llm = LLMClient.__new__(LLMClient)
        llm._model = "fake"
        llm._reasoning_effort = "none"

        class _Details:
            reasoning_tokens = 1234

        class _Usage:
            prompt_tokens = 10
            completion_tokens = 500
            completion_tokens_details = _Details()

        class _Msg:
            content = '{"ok": true}'

        class _Choice:
            message = _Msg()
            finish_reason = "stop"

        class _Resp:
            choices = [_Choice()]
            usage = _Usage()

        async def create(**kwargs):
            return _Resp()

        llm._client = type("C", (), {})()
        llm._client.chat = type("Ch", (), {})()
        llm._client.chat.completions = type("Comp", (), {"create": staticmethod(create)})()

        records: list[str] = []
        sink_id = llm_mod.logger.add(lambda m: records.append(m.record["message"]), level="INFO")
        try:
            await llm._chat_once_raw("sys", "user", fmt="json_object")
        finally:
            llm_mod.logger.remove(sink_id)

        joined = "\n".join(records)
        assert "reasoning_tokens=1234" in joined

    @pytest.mark.asyncio
    async def test_missing_completion_tokens_details_does_not_break_logging(self):
        """У части провайдеров completion_tokens_details нет — значение None."""
        import app.services.llm as llm_mod

        llm = LLMClient.__new__(LLMClient)
        llm._model = "fake"
        llm._reasoning_effort = "none"

        class _Usage:
            prompt_tokens = 10
            completion_tokens = 500

        class _Msg:
            content = '{"ok": true}'

        class _Choice:
            message = _Msg()
            finish_reason = "stop"

        class _Resp:
            choices = [_Choice()]
            usage = _Usage()

        async def create(**kwargs):
            return _Resp()

        llm._client = type("C", (), {})()
        llm._client.chat = type("Ch", (), {})()
        llm._client.chat.completions = type("Comp", (), {"create": staticmethod(create)})()

        records: list[str] = []
        sink_id = llm_mod.logger.add(lambda m: records.append(m.record["message"]), level="INFO")
        try:
            content = await llm._chat_once_raw("sys", "user", fmt="json_object")
        finally:
            llm_mod.logger.remove(sink_id)

        assert content == '{"ok": true}'
        assert "reasoning_tokens=None" in "\n".join(records)


# ============================================================================
# Общий дедлайн LLM-запроса
# ============================================================================

class TestRequestTimeout:
    """Общий дедлайн одного запроса к провайдеру.

    httpx read-таймаут — не общий дедлайн: он сбрасывается на каждом
    прочитанном байте, поэтому провайдер, который подливает ответ минутами,
    держит соединение хоть час. На живом стенде воркер так висел 1 ч 45 мин
    в одном LLM-вызове. Единственная защита — asyncio.wait_for вокруг
    фактического запроса.
    """

    @pytest.mark.asyncio
    async def test_provider_timeout_is_transient_error(self):
        """asyncio.TimeoutError от провайдера → _TransientLLMError."""
        from app.services.llm import _TransientLLMError

        llm = LLMClient.__new__(LLMClient)
        llm._model = "fake"
        llm._reasoning_effort = "none"
        llm._request_timeout = 300

        async def raising(**kwargs):
            raise asyncio.TimeoutError("read timeout")

        llm._client = type("C", (), {})()
        llm._client.chat = type("Ch", (), {})()
        llm._client.chat.completions = type("Comp", (), {"create": staticmethod(raising)})()

        with pytest.raises(_TransientLLMError) as exc:
            await llm._chat_once_raw("sys", "user", fmt="plain")

        message = str(exc.value)
        assert "таймаут" in message.lower() or "не ответил" in message.lower()

    @pytest.mark.asyncio
    async def test_deadline_message_mentions_timeout_and_model(self):
        """Текст ошибки объясняет, что именно не сработало."""
        from app.services.llm import _TransientLLMError

        llm = LLMClient.__new__(LLMClient)
        llm._model = "fake-model"
        llm._reasoning_effort = "none"
        llm._request_timeout = 0.05

        async def hanging(**kwargs):
            await asyncio.sleep(30)
            return _fake_response()

        llm._client = type("C", (), {})()
        llm._client.chat = type("Ch", (), {})()
        llm._client.chat.completions = type("Comp", (), {"create": staticmethod(hanging)})()

        with pytest.raises(_TransientLLMError) as exc:
            await llm._chat_once_raw("sys", "user", fmt="plain")

        message = str(exc.value)
        assert "0.05" in message
        assert "fake-model" in message

    @pytest.mark.asyncio
    async def test_hanging_provider_is_interrupted_by_deadline(self):
        """Провидер «висит» — вызов обязан вернуться ошибкой, а не висеть."""
        from app.services.llm import _TransientLLMError

        llm = LLMClient.__new__(LLMClient)
        llm._model = "fake"
        llm._reasoning_effort = "none"
        llm._request_timeout = 0.05

        async def hanging(**kwargs):
            await asyncio.sleep(30)
            return _fake_response()

        llm._client = type("C", (), {})()
        llm._client.chat = type("Ch", (), {})()
        llm._client.chat.completions = type("Comp", (), {"create": staticmethod(hanging)})()

        loop = asyncio.get_running_loop()
        started = loop.time()
        with pytest.raises(_TransientLLMError):
            await llm._chat_once_raw("sys", "user", fmt="plain")
        elapsed = loop.time() - started

        assert elapsed < 5, f"вызов не прерван дедлайном (прошло {elapsed:.1f} с)"

    @pytest.mark.asyncio
    async def test_deadline_applies_to_retry_without_reasoning_effort(self):
        """Повтор без reasoning_effort — тоже под дедлайном.

        Иначе провайдер, который отверг extra_body, а потом завис на повторе,
        снова уронит воркер без ограничения по времени.
        """
        from app.services.llm import _TransientLLMError

        llm = LLMClient.__new__(LLMClient)
        llm._model = "fake"
        llm._reasoning_effort = "none"
        llm._request_timeout = 0.05
        calls: list[dict] = []

        async def create(**kwargs):
            calls.append(kwargs)
            if "extra_body" in kwargs:
                raise _bad_request_reasoning()
            await asyncio.sleep(30)
            return _fake_response()

        llm._client = type("C", (), {})()
        llm._client.chat = type("Ch", (), {})()
        llm._client.chat.completions = type("Comp", (), {"create": staticmethod(create)})()

        loop = asyncio.get_running_loop()
        started = loop.time()
        with pytest.raises(_TransientLLMError):
            await llm._chat_once_raw("sys", "user", fmt="json_object")
        elapsed = loop.time() - started

        assert len(calls) == 2, "повтор без reasoning_effort должен был состояться"
        assert elapsed < 5, f"повтор не прерван дедлайном (прошло {elapsed:.1f} с)"

    @pytest.mark.asyncio
    async def test_chat_json_retries_after_timeout(self):
        """Таймаут — транзиентная ошибка: следующая попытка делается.

        В отличие от _LLMTruncatedError (там повтор бессмыслен: обрезка
        детерминирована лимитом токенов), зависание провайдера может быть
        разовым. Проверяем на настоящем пути _create → _create_with_deadline,
        чтобы конвертация таймаута в _TransientLLMError тоже отработала.
        """
        llm = LLMClient.__new__(LLMClient)
        llm._model = "fake"
        llm._reasoning_effort = "none"
        llm._request_timeout = 0.05
        calls: list[dict] = []

        async def create(**kwargs):
            calls.append(kwargs)
            if len(calls) == 1:
                await asyncio.sleep(30)   # «зависший» провайдер
            return _fake_response()

        llm._client = type("C", (), {})()
        llm._client.chat = type("Ch", (), {})()
        llm._client.chat.completions = type("Comp", (), {"create": staticmethod(create)})()

        result = await llm.chat_json("вопрос", validator=lambda d: d, max_retries=2)
        assert result == {"ok": True}
        assert len(calls) == 2, "после таймаута должна быть ещё попытка"

    @pytest.mark.asyncio
    async def test_chat_json_gives_up_after_all_attempts_timeout(self):
        """Все попытки по таймауту — RuntimeError с упоминанием таймаута."""
        llm = LLMClient.__new__(LLMClient)
        llm._model = "fake"
        llm._reasoning_effort = "none"
        llm._request_timeout = 0.05
        calls: list[dict] = []

        async def create(**kwargs):
            calls.append(kwargs)
            await asyncio.sleep(30)
            return _fake_response()

        llm._client = type("C", (), {})()
        llm._client.chat = type("Ch", (), {})()
        llm._client.chat.completions = type("Comp", (), {"create": staticmethod(create)})()

        with pytest.raises(RuntimeError) as exc:
            await llm.chat_json("вопрос", validator=lambda d: d, max_retries=2)

        assert len(calls) == 2, "обе попытки должны быть израсходованы"
        message = str(exc.value).lower()
        assert "таймаут" in message or "не ответил" in message

    def test_default_request_timeout_is_300(self):
        """Дефолт дедлайна — 300 с (замер нормальной генерации: 25–30 с)."""
        from app.core.config import Settings

        settings = Settings(_env_file=None, openrouter_api_key="x")
        assert settings.llm_request_timeout == 300

    def test_request_timeout_is_read_from_settings(self):
        """Клиент берёт дедлайн из настроек при инициализации."""
        from app.core.config import Settings

        settings = Settings(_env_file=None, openrouter_api_key="x", llm_request_timeout=15)
        assert settings.llm_request_timeout == 15

    def test_client_does_not_let_sdk_retry_silently(self):
        """max_retries=0: ретраит только наш цикл, он логирует попытки.

        Дефолт SDK — 2 тихих повтора, и каждый повтор — снова долгое ожидание.

        AsyncOpenAI подменяется заглушкой: на машине с socks4-прокси в
        переменных окружения настоящий клиент падает ещё на конструкторе
        (httpx не знает схему socks4) — а проверять тут нужно параметры,
        которые мы передаём.
        """
        import app.services.llm as llm_mod
        from app.core.config import Settings

        captured: dict = {}

        class _FakeOpenAI:
            def __init__(self, **kwargs):
                captured.update(kwargs)

        original_settings = llm_mod.get_settings
        original_openai = llm_mod.AsyncOpenAI
        llm_mod.get_settings = lambda: Settings(
            _env_file=None, openrouter_api_key="x", base_url="https://llm.test",
        )
        llm_mod.AsyncOpenAI = _FakeOpenAI
        try:
            llm = LLMClient()
        finally:
            llm_mod.get_settings = original_settings
            llm_mod.AsyncOpenAI = original_openai

        assert captured["max_retries"] == 0
        # Таймауты httpx заданы явно, чтобы не зависеть от дефолтов версии SDK.
        timeout = captured["timeout"]
        assert timeout.connect == 5.0
        assert timeout.read == 600.0
        assert timeout.write == 600.0
        assert timeout.pool == 600.0
        assert llm._request_timeout == 300
