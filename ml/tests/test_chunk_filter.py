"""Тесты фильтра служебного мусора из текста материала."""
from app.services.chunk_filter import clean_text, is_duplicate, is_noise


def test_removes_separator_lines():
    text = "====\n----\n~~~~\n***\nСодержание лекции про матрицы."
    assert "====" not in clean_text(text)
    assert "----" not in clean_text(text)
    assert "~~~~" not in clean_text(text)
    assert "Содержание лекции про матрицы." in clean_text(text)


def test_keeps_table_frame_lines():
    """Рамка таблицы — тоже служебное, но из одного `|` не отличить
    содержимое ячейки, поэтому такую строку чистим."""
    text = "|\n|---|\nТекст лекции."
    cleaned = clean_text(text)
    assert "|---|" not in cleaned
    assert "Текст лекции." in cleaned


def test_removes_page_numbers():
    text = "12\n- 15 -\nСтр 5\nСтраница 7\nPage 3\n\nАбзац лекции."
    cleaned = clean_text(text)
    assert "Стр 5" not in cleaned
    assert "Страница 7" not in cleaned
    assert "Page 3" not in cleaned
    assert "Абзац лекции." in cleaned


def test_removes_table_of_contents_lines():
    text = "Введение …… 5\nГлава 1. Основы ....... 17\nТекст лекции."
    cleaned = clean_text(text)
    assert "Введение …… 5" not in cleaned
    assert "Глава 1. Основы ....... 17" not in cleaned
    assert "Текст лекции." in cleaned


def test_removes_row_counters():
    text = "(1 row)\n(3 строки)\n(2 rows in set)\nОсновной текст лекции."
    cleaned = clean_text(text)
    assert "(1 row)" not in cleaned
    assert "(3 строки)" not in cleaned
    assert "(2 rows in set)" not in cleaned
    assert "Основной текст лекции." in cleaned


def test_removes_ministry_header():
    text = (
        "МИНИСТЕРСТВО НАУКИ И ВЫСШЕГО ОБРАЗОВАНИЯ РОССИЙСКОЙ ФЕДЕРАЦИИ\n"
        "УТВЕРЖДАЮ\n"
        "Текст лекции."
    )
    cleaned = clean_text(text)
    assert "МИНИСТЕРСТВО" not in cleaned
    assert "УТВЕРЖДАЮ" not in cleaned
    assert "Текст лекции." in cleaned


def test_keeps_prikaz_inside_sentence():
    """«ПРИКАЗ» в середине предложения — это содержание, а не бланк."""
    text = "Издан приказ о зачислении студентов в магистратуру."
    assert "приказ" in clean_text(text)


def test_removes_contact_lines():
    text = "Тел: +7 (495) 000-00-00\nE-mail: info@example.com\nhttp://example.com\nЛекция."
    cleaned = clean_text(text)
    assert "info@example.com" not in cleaned
    assert "http://example.com" not in cleaned
    assert "Лекция." in cleaned


def test_clean_text_keeps_ordinary_learning_text():
    text = (
        "Матрица — это таблица чисел, в которой хранятся коэффициенты "
        "уравнения. Определитель матрицы вычисляется по формуле Лейкса."
    )
    assert clean_text(text) == text


def test_is_noise_on_short_text():
    assert is_noise("Стр. 5") is True
    assert is_noise("") is True
    assert is_noise("   \n  \n ") is True


def test_is_noise_on_meaningful_text():
    text = (
        "Определитель матрицы — это число, которое вычисляется по формуле "
        "Лейкса через миноры и соответствует определителю преобразования."
    )
    assert is_noise(text) is False


def test_is_noise_on_repeated_token():
    assert is_noise("Стр 5 Стр 5 Стр 5 Стр 5 Стр 5 Стр 5") is True


def test_is_duplicate_true():
    previous = (
        "Определитель матрицы — это число, вычисляемое по формуле Лейкса "
        "через миноры соответствующего порядка."
    )
    text = "Определитель матрицы — это число, вычисляемое по формуле Лейкса через миноры"
    assert is_duplicate(text, previous) is True


def test_is_duplicate_false_for_different_text():
    previous = "Определитель матрицы — это число, вычисляемое по формуле Лейкса."
    text = "Собственные значения матрицы находятся из характеристического уравнения."
    assert is_duplicate(text, previous) is False


def test_is_duplicate_false_for_short_text():
    """Короткое совпадение — ложное срабатывание: общие слова есть у всех."""
    previous = "Это очень длинный предыдущий чанк текста с общим словом матрица внутри."
    assert is_duplicate("матрица", previous) is False


def test_is_duplicate_ignores_case_and_spaces():
    previous = (
        "ОПРЕДЕЛИТЕЛЬ   МАТРИЦЫ — ЭТО ЧИСЛО, ВЫЧИСЛЯЕМОЕ ПО ФОРМУЛЕ ЛЕЙКСА "
        "ЧЕРЕЗ МИНОРЫ."
    )
    text = "определитель матрицы — это число, вычисляемое по формуле лейкса через миноры"
    assert is_duplicate(text, previous) is True
