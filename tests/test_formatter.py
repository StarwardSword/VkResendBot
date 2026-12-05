from __future__ import annotations

from src.adapters.telegram.formatter import (
    format_text_message,
    format_wall_post,
    split_text,
)
from src.core.models import UnifiedMessage, WallPost


def test_format_text_message_escapes_html() -> None:
    msg = UnifiedMessage(
        sender_name="Иван <Admin>",
        text="Привет & <b>мир</b>!",
    )
    formatted = format_text_message(msg)
    assert formatted == "<b>Иван &lt;Admin&gt;</b>\nПривет &amp; &lt;b&gt;мир&lt;/b&gt;!"


def test_format_text_message_without_text() -> None:
    msg = UnifiedMessage(sender_name="Анна", text="   ")
    assert format_text_message(msg) == "<b>Анна</b>"


def test_split_text_short() -> None:
    assert split_text("короткий текст", max_length=100) == ["короткий текст"]


def test_split_text_by_newlines_and_spaces() -> None:
    text = "Первая строка\nВторая строка\nТретья строка"
    chunks = split_text(text, max_length=20)
    assert chunks == ["Первая строка", "Вторая строка", "Третья строка"]
    assert all(len(c) <= 20 for c in chunks)


def test_split_text_hard_cut_long_word() -> None:
    text = "a" * 25
    chunks = split_text(text, max_length=10)
    assert chunks == ["a" * 10, "a" * 10, "a" * 5]


def test_format_wall_post_with_sender_and_escaping() -> None:
    post = WallPost(
        author="Клуб <Python>",
        text="1 < 2 & 3 > 2",
        url="https://vk.com/wall-10_20",
    )
    rendered = format_wall_post(post, sender_name="Захар")
    assert rendered == (
        '<b>Захар</b>\n'
        '📌 <b><a href="https://vk.com/wall-10_20">Клуб &lt;Python&gt;</a></b>\n'
        '1 &lt; 2 &amp; 3 &gt; 2'
    )
