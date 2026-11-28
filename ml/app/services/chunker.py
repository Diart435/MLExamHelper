from __future__ import annotations

import re

from loguru import logger

_SEPARATORS = ["\n\n", "\n", ". ", " ", ""]
_MAX_RECURSIVE_LEN = 800

# Маркер границы страницы. Ставится парсером PDF между страницами: без него
# страницы склеиваются в один поток, и при индексации невозможно понять, на
# какой странице лежит чанк. `\f` (form feed) — управляющий символ, в
# обычном тексте лекции не встречается, поэтому коллизий нет.
PAGE_BREAK = "\f"

# Признаки заголовка. Наборы намеренно консервативные: обычное предложение
# не должно выглядеть как заголовок, иначе в `heading` попадёт мусор.
_HEADING_WORDS = (
    "Глава",
    "Раздел",
    "Тема",
    "Содержание",
    "Введение",
    "Заключение",
    "Лекция",
    "Часть",
)
_HEADING_WORD_RE = re.compile(
    r"^(?:" + "|".join(_HEADING_WORDS) + r")\b", re.IGNORECASE
)
# Нумерованный заголовок: «1. Введение», «2.1. Модель»
_NUMBERED_HEADING_RE = re.compile(r"^\d{1,2}(?:\.\d{1,2})*\.?\s+\S")
# Строка целиком из заглавных букв (кириллица/латиница) + пробелы/знаки.
_ALL_CAPS_RE = re.compile(r"^[0-9A-ZА-ЯЁ\s\.\-–—:;,'\"()№]+$")

# Заголовок не длиннее этого: длинная строка — это абзац, а не заголовок.
_MAX_HEADING_LEN = 120


def _split_once(text: str, sep: str) -> list[str]:
    if sep == "":
        return list(text)
    return [p for p in text.split(sep) if p]


def _split_recursive(
    text: str, seps: list[str], max_len: int = _MAX_RECURSIVE_LEN
) -> list[tuple[str, int]]:
    """Разрезать текст на куски, сохранив смещение каждого куска в тексте.

    Смещение нужно, чтобы знать, на какой странице и в каком разделе лежит
    чанк: страницы склеены, а страница определяется по позиции.

    `max_len` — максимальная длина куска: до неё текст режется. Это
    верхняя граница «зерна», из которого потом собираются чанки нужного
    размера.
    """
    if not seps or len(text) <= max_len:
        return [(text, 0)]
    sep = seps[0]
    parts = _split_once(text, sep) if sep else list(text)
    result: list[tuple[str, int]] = []
    # Позиция каждой части в исходном тексте: идём по частям и ищем их
    # последовательно, начиная с текущего смещения.
    cursor = 0
    for p in parts:
        idx = text.find(p, cursor)
        if idx < 0:
            # Часть не найдена (бывает при пустой строке-разделителе) —
            # fallback: ищем с начала.
            idx = text.find(p)
            if idx < 0:
                idx = cursor
        cursor = idx + len(p)
        if len(p) <= max_len:
            result.append((p, idx))
        else:
            for sub, sub_off in _split_recursive(p, seps[1:], max_len):
                result.append((sub, idx + sub_off))
    return result


def _content_len(source: str, start: int, end: int) -> int:
    """Длина «содержательной» части среза — без хвостовых пробелов.

    Между кусками в исходнике остаются переводы строк и пробелы, они не
    являются содержанием и не должны раздувать чанк сверх chunk_size.
    """
    return len(source[start:end].strip())


def _merge_with_overlap(
    pieces: list[tuple[str, int]], chunk_size: int, overlap: int, source: str = ""
) -> list[tuple[str, int]]:
    """Склеить мелкие куски в чанки, сохранив смещение начала каждого.

    Чанк — это **непрерывный срез исходного текста**: смещение указывает
    ровно туда, откуда чанк начинается, поэтому
    `source[start:start+len(chunk)] == chunk`. Так смещение можно
    использовать для определения страницы и заголовка чанка.

    Перекрытие (overlap) нужно, чтобы чанк не начинался с середины фразы:
    следующий чанк начинается с хвоста предыдущего. Из-за перекрытия
    соседние чанки частично дублируют друг друга — это отсекается
    фильтром дублей (`chunk_filter.is_duplicate`).

    Куски склеиваются по исходному тексту, а не склеиванием строк с
    пробелом: так сохраняются исходные переводы строк и абзацные
    разделители, а главное — остаётся точный offset.
    """
    chunks: list[tuple[str, int]] = []
    current_start: int | None = None
    current_end: int | None = None
    for piece, offset in pieces:
        stripped = piece.strip()
        if not stripped:
            continue
        # Границы куска в исходном тексте (без окружающих пробелов).
        lead = len(piece) - len(piece.lstrip())
        p_start = offset + lead
        p_end = p_start + len(stripped)
        if current_start is None:
            current_start, current_end = p_start, p_end
            continue
        # Кандидат на следующий чанк: текущий + этот кусок. Длину считаем
        # по «содержательной» части — без хвостовых пробелов и разделителей
        # между кусками, иначе чанк систематически длиннее chunk_size.
        if _content_len(source, current_start, p_end) > chunk_size and current_end is not None:
            chunks.append((source[current_start:current_end], current_start))
            # Перекрытие: новый чанк начинается с хвоста предыдущего.
            overlap_start = max(current_start, current_end - overlap)
            current_start = overlap_start
            current_end = p_end
        else:
            current_end = p_end
    if current_start is not None and current_end is not None:
        chunks.append((source[current_start:current_end], current_start))
    logger.info(f"Chunked text into {len(chunks)} chunks (size={chunk_size}, overlap={overlap})")
    return chunks


def split_text_with_spans(
    text: str, chunk_size: int = 800, overlap: int = 100
) -> list[tuple[str, int]]:
    """Нарезка текста с сохранением смещения начала каждого чанка.

    Возвращает список `(текст_чанка, смещение_в_исходном_тексте)`. Смещение
    позволяет определить страницу и заголовок чанка — по позиции в тексте.
    """
    if not text or not text.strip():
        return []
    if len(text) <= chunk_size:
        return [(text.strip(), 0)]
    # «Зерно» нарезки — не больше chunk_size: иначе крупный кусок (например,
    # целый абзац без точек) попал бы в чанк целиком и раздувал его.
    pieces = _split_recursive(text, _SEPARATORS, max_len=chunk_size)
    return _merge_with_overlap(pieces, chunk_size, overlap, text)


def split_text(text: str, chunk_size: int = 800, overlap: int = 100) -> list[str]:
    """
    Recursive text splitter.
    Tries \\n\\n -> \\n -> '. ' -> ' ' -> '' until each piece fits in chunk_size.
    Adjacent small pieces are merged; overlap is added between merged chunks.
    """
    return [t for t, _ in split_text_with_spans(text, chunk_size, overlap)]


def detect_heading(lines: list[str]) -> str | None:
    """Найти последний заголовок среди строк перед началом чанка.

    `lines` — последние непустые строки текста до начала чанка (в порядке
    появления). Возвращаем последнюю строку-кандидата в заголовок, иначе None.

    Признаки заголовка намеренно консервативные, иначе в `heading` попадут
    обычные предложения:
      - длина < 120 символов;
      - строка не заканчивается точкой/!/ ?/;/,;
      - и при этом: строка целиком из заглавных букв, ИЛИ начинается со
        слова «Глава»/«Раздел»/«Тема»/…, ИЛИ это нумерованный заголовок
        вида «1.2. Название».
    """
    for raw in reversed(lines or []):
        line = (raw or "").strip()
        if not line:
            continue
        if len(line) >= _MAX_HEADING_LEN:
            continue
        if line.endswith((".", "!", "?", ";", ",")):
            continue
        if _NUMBERED_HEADING_RE.match(line):
            return line
        if _HEADING_WORD_RE.match(line):
            return line
        if len(line) >= 3 and _ALL_CAPS_RE.match(line):
            # Из заглавных букв должно быть хотя бы несколько — иначе это
            # строка из цифр/знаков, а не заголовок.
            letters = [ch for ch in line if ch.isalpha()]
            if len(letters) >= 3 and all(ch.isupper() for ch in letters):
                return line
    return None
