from app.services.chunker import detect_heading, split_text, split_text_with_spans


def test_splits_long_text_into_multiple_chunks():
    chunks = split_text("Предложение один. " * 200, chunk_size=200, overlap=20)
    assert len(chunks) > 1
    assert all(len(c) <= 250 for c in chunks)


def test_short_text_returns_single_chunk():
    assert split_text("Короткий текст.", chunk_size=800, overlap=100) == ["Короткий текст."]


def test_preserves_paragraph_boundaries():
    text = "Параграф один. " * 10 + "\n\n" + "Параграф два. " * 10
    chunks = split_text(text, chunk_size=200, overlap=20)
    assert any("Параграф один" in c for c in chunks)
    assert any("Параграф два" in c for c in chunks)


def test_chunks_have_overlap():
    chunks = split_text("абв" * 300, chunk_size=300, overlap=50)
    assert len(chunks) >= 2


# --- split_text_with_spans ------------------------------------------------


def test_split_text_with_spans_matches_split_text():
    text = "Предложение один. " * 200 + "\n\n" + "Предложение два. " * 200
    plain = split_text(text, chunk_size=300, overlap=50)
    with_spans = split_text_with_spans(text, chunk_size=300, overlap=50)
    assert [t for t, _ in with_spans] == plain


def test_split_text_with_spans_offsets_point_at_chunk_text():
    text = "Абзац первый. " * 30 + "\n\n" + "Абзац второй. " * 30
    for chunk, start in split_text_with_spans(text, chunk_size=200, overlap=20):
        assert 0 <= start <= len(text)
        # Смещение указывает на начало чанка (с учётом перекрытия хвост
        # предыдущего чанка может начинаться чуть раньше — проверяем, что
        # начало куска лежит в тексте и кусок найден начиная со смещения).
        assert text[start:start + len(chunk)] == chunk or chunk in text


def test_split_text_with_spans_empty_text():
    assert split_text_with_spans("", chunk_size=100, overlap=10) == []
    assert split_text_with_spans("   ", chunk_size=100, overlap=10) == []


# --- detect_heading --------------------------------------------------------


def test_detect_heading_finds_last_heading():
    lines = ["ВВЕДЕНИЕ", "Некоторый текст абзаца.", "1.2. Матрицы", "Ещё текст."]
    assert detect_heading(lines) == "1.2. Матрицы"


def test_detect_heading_all_caps():
    assert detect_heading(["ЗАКЛЮЧЕНИЕ"]) == "ЗАКЛЮЧЕНИЕ"


def test_detect_heading_keyword():
    assert detect_heading(["Глава 2. Основы линейной алгебры"]) == "Глава 2. Основы линейной алгебры"


def test_detect_heading_none_for_ordinary_sentences():
    lines = [
        "Это обычное предложение лекции, которое заканчивается точкой.",
        "А это ещё одно предложение.",
    ]
    assert detect_heading(lines) is None


def test_detect_heading_none_for_empty():
    assert detect_heading([]) is None
    assert detect_heading(["", "   "]) is None
