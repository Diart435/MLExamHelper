"""Фильтрация служебного мусора из текста материала.

Зачем: материалы — это PDF-лекции из LMS. В начале файла идёт бланк
(шапка министерства, реквизиты, оглавление с точечными лидерами, номера
страниц, разделители вида `====`). Это НЕ содержание предмета, но модель
строит по нему вопросы («в каком министерстве выдан документ»). Поэтому
мусор вырезается ДО эмбеддинга: в pgvector попадает только содержание.

Модуль самодостаточен — без БД, без сети, без импортов из приложения:
его можно вызывать и из воркера, и из тестов.

Три функции:
  - `clean_text(text)` — выкинуть служебные строки, вернуть остаток;
  - `is_noise(text)`   — весь остаток — мусор (выбросить чанк целиком);
  - `is_duplicate(text, previous)` — текст уже содержится в предыдущем
    (следствие `overlap`: соседние чанки перекрываются).
"""
from __future__ import annotations

import re

# Символы, из которых состоит «линейка» — разделитель, рамка таблицы.
_SEPARATORS = "=-_*~·—–."

# Служебные префиксы строк. Сравнение — по верхнему регистру, но проверяем
# НАЧАЛО строки: «ПРИКАЗ» в середине предложения — это содержательный текст.
_HEADER_PREFIXES = (
    "МИНИСТЕРСТВ",
    "ФЕДЕРАЛЬНОЕ АГЕНТСТВО",
    "ПРАВИТЕЛЬСТВО",
    "УТВЕРЖДАЮ",
    "УТВЕРЖДЕНО",
    "ПРИКАЗ",
)

# Контактные строки: почта/сайт/телефон. Ищем по началу строки.
_CONTACT_PREFIXES = ("ТЕЛ", "ФАКС", "ТЕЛЕФОН", "E-MAIL", "WWW.", "HTTP://", "HTTPS://")

# Номер страницы: «12», «- 12 -», «Стр 5», «Page 7».
_PAGE_NUMBER_RE = re.compile(r"^\s*[-–—]?\s*\d{1,4}\s*[-–—]?\s*$")
_PAGE_WORD_RE = re.compile(r"^\s*(стр|страница|page)\s*\.?\s*\d{1,4}\s*$", re.IGNORECASE)

# Оглавление: «Введение …… 5», «Глава 2 .... 17». Требуем 4+ точек подряд
# (либо многоточие «…») и число в конце строки.
_TOC_RE = re.compile(r"^.*(?:[.·]{4,}|…+)\s*\d{1,4}\s*$")

# Служебный счётчик результата: «(1 row)», «(3 строки)», «(2 rows in set)».
_ROWCOUNT_RE = re.compile(
    r"^\s*\(\s*\d+\s*(rows?|строк[иуа]?|запис[ейь]?|rows?\s+in\s+set)\s*\)\s*$",
    re.IGNORECASE,
)

# Значимые символы — буквы и цифры. Всё остальное (пунктуация, пробелы)
# в счёт «содержательности» не идёт.
_MEANINGFUL_RE = re.compile(r"[0-9A-Za-zА-Яа-яЁё]")

# Порог содержательности: меньше — это обрывок, а не знание.
_MIN_MEANINGFUL = 40

# Минимальная длина совпадения для `is_duplicate`: короткие куски совпадают
# случайно (общие слова «определение», «далее»), и их отбрасывание режет
# содержание.
_MIN_DUPLICATE_LEN = 60


def _is_separator_line(stripped: str) -> bool:
    """Строка — разделитель или рамка таблицы.

    Допускаем одиночный `|` (вертикальная линия рамки) и комбинации
    `|` с `+`/`-` — это рамка, а не текст.
    """
    if not stripped:
        return False
    core = stripped.replace(" ", "")
    if not core:
        return False
    if set(core) <= set(_SEPARATORS):
        return len(core) >= 3
    # Рамка таблицы: `|`, `|---|`, `+---+`, `|-|-|`
    if set(core) <= set("|+-"):
        return True
    return False


def _is_contact_line(stripped: str) -> bool:
    """Контактная строка: телефон, факс, e-mail, адрес сайта."""
    upper = stripped.upper()
    for prefix in _CONTACT_PREFIXES:
        if upper.startswith(prefix):
            # По условию контактная строка должна содержать «:» или «://».
            # Одиночное «Тел» без номера — не реквизит.
            if ":" in stripped or "://" in stripped:
                return True
    return False


def clean_text(text: str) -> str:
    """Убрать служебные строки из текста. Остальное возвращается как есть.

    Правила (каждая — отдельная строка, остальные строки не трогаются):
      - разделители (`====`, `----`, `~~~~`) и рамки таблиц;
      - номера страниц (`12`, `- 12 -`, `Стр 5`, `Page 7`);
      - строки оглавления с точечными лидерами (`Введение …… 5`);
      - счётчики результата (`(1 row)`);
      - бланковая шапка (`МИНИСТЕРСТВО …`, `УТВЕРЖДАЮ`, `ПРИКАЗ` в начале строки);
      - контактные реквизиты (`Тел: …`, `E-mail: …`, `http://…`).
    """
    if not text:
        return ""
    kept: list[str] = []
    for raw_line in text.split("\n"):
        stripped = raw_line.strip()
        if not stripped:
            # Пустые строки сохраняем как разделители абзацев — они несут
            # структуру и не являются мусором.
            kept.append(raw_line)
            continue
        if _is_separator_line(stripped):
            continue
        if _PAGE_NUMBER_RE.match(stripped) or _PAGE_WORD_RE.match(stripped):
            continue
        if _TOC_RE.match(stripped):
            continue
        if _ROWCOUNT_RE.match(stripped):
            continue
        upper = stripped.upper()
        if any(upper.startswith(prefix) for prefix in _HEADER_PREFIXES):
            continue
        if _is_contact_line(stripped):
            continue
        kept.append(raw_line)
    return "\n".join(kept)


def _meaningful_count(text: str) -> int:
    """Сколько в тексте букв и цифр (без пробелов и пунктуации)."""
    return len(_MEANINGFUL_RE.findall(text))


def _is_repeated_token(text: str) -> bool:
    """Текст состоит из повторов одного короткого токена.

    Пример: «Стр. 5 Стр. 5 Стр. 5» — это не содержание, а размноженный
    колонтитул. Токеном считаем слово из 1..4 букв/цифр; если все слова
    текста — один и тот же короткий токен, текст — мусор.
    """
    words = re.findall(r"[0-9A-Za-zА-Яа-яЁё]+", text)
    if len(words) < 3:
        return False
    tokens = {w for w in words if len(w) <= 4}
    if len(tokens) != 1:
        return False
    # Все слова текста — один и тот же короткий токен.
    return all(w.lower() in tokens for w in words)


def is_noise(text: str) -> bool:
    """Весь текст — мусор, его не надо индексировать.

    Правила:
      - после `clean_text` осталось меньше 40 значимых символов (букв/цифр) —
        это обрывок, а не знание;
      - текст — повторы одного короткого токена.
    """
    cleaned = clean_text(text)
    if not cleaned.strip():
        return True
    if _meaningful_count(cleaned) < _MIN_MEANINGFUL:
        return True
    return _is_repeated_token(cleaned)


def _normalize(text: str) -> str:
    """Нормализация для сравнения: нижний регистр + схлопнутые пробелы."""
    return re.sub(r"\s+", " ", text.lower()).strip()


def is_duplicate(text: str, previous: str) -> bool:
    """Текст уже содержится в предыдущем — это дубль из-за `overlap`.

    Нормализуем оба (нижний регистр, схлопнутые пробелы) и проверяем, что
    нормализованный `text` — подстрока нормализованного `previous`.
    Порог длины (60 символов) отсекает ложные срабатывания на коротких
    кусках: у соседних чанков часто совпадают отдельные слова.
    """
    norm_text = _normalize(text)
    norm_prev = _normalize(previous)
    if len(norm_text) < _MIN_DUPLICATE_LEN:
        return False
    if not norm_prev:
        return False
    return norm_text in norm_prev
