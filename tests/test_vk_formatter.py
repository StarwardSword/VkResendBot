from __future__ import annotations

from src.adapters.vk.formatter import (
    format_vk_text_message,
    format_vk_video_fallback,
    split_vk_text,
)
from src.core.models import ReplyContext, UnifiedMessage, VideoAttachment


def test_format_vk_text_message_with_reply_and_forward() -> None:
    msg = UnifiedMessage(
        sender_name="Иван",
        text="Привет из TG!",
        reply_to=ReplyContext(sender_name="Анна", text="Как дела?"),
        forwarded_from="Канал «Новости»",
        forwarded_url="https://t.me/news/10",
    )

    formatted = format_vk_text_message(msg)
    assert formatted == (
        "Иван:\n"
        "↩️ В ответ Анна: «Как дела?»\n"
        "↪️ Переслано от Канал «Новости» (https://t.me/news/10)\n"
        "Привет из TG!"
    )


def test_format_vk_video_fallback_too_large() -> None:
    video = VideoAttachment(title="big.mp4", too_large=True)
    text = format_vk_video_fallback(video)
    assert "big.mp4" in text
    assert "20 МБ" in text


def test_split_vk_text() -> None:
    chunks = split_vk_text("слово " * 10, max_length=20)
    assert len(chunks) > 1
    assert all(len(c) <= 20 for c in chunks)
