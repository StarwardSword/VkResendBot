from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path
from unittest.mock import AsyncMock

import pytest
from aiogram.exceptions import TelegramNetworkError, TelegramRetryAfter
from aiogram.methods import SendMessage

from src.adapters.telegram import target as target_module
from src.adapters.telegram.target import TelegramTarget
from src.core.models import (
    ForwardedMessage,
    PhotoAttachment,
    ReplyContext,
    UnifiedMessage,
    VideoAttachment,
    WallPost,
)

CHAT_ID = -100111222


def _make_target() -> tuple[TelegramTarget, AsyncMock]:
    mock_bot = AsyncMock()
    tg = TelegramTarget(bot=mock_bot)  # type: ignore[arg-type]
    return tg, mock_bot


async def test_send_single_photo_with_caption() -> None:
    tg, mock_bot = _make_target()
    msg = UnifiedMessage(
        sender_name="Иван",
        text="Смотрите фото",
        photos=[PhotoAttachment(url="https://img/1.jpg")],
    )

    await tg.send(CHAT_ID, msg)

    mock_bot.send_photo.assert_awaited_once_with(
        chat_id=CHAT_ID,
        photo="https://img/1.jpg",
        caption="<b>Иван</b>\nСмотрите фото",
    )
    mock_bot.send_message.assert_not_awaited()


async def test_send_multiple_photos_as_media_group() -> None:
    tg, mock_bot = _make_target()
    msg = UnifiedMessage(
        sender_name="Иван",
        text="Альбом",
        photos=[
            PhotoAttachment(url="https://img/1.jpg"),
            PhotoAttachment(url="https://img/2.jpg"),
        ],
    )

    await tg.send(CHAT_ID, msg)

    mock_bot.send_media_group.assert_awaited_once()
    call_kwargs = mock_bot.send_media_group.call_args.kwargs
    assert call_kwargs["chat_id"] == CHAT_ID
    assert len(call_kwargs["media"]) == 2
    assert call_kwargs["media"][0].caption == "<b>Иван</b>\nАльбом"


async def test_send_photo_with_long_caption_splits_text_first() -> None:
    tg, mock_bot = _make_target()
    msg = UnifiedMessage(
        sender_name="Иван",
        text="А" * 1200,
        photos=[PhotoAttachment(url="https://img/1.jpg")],
    )

    await tg.send(CHAT_ID, msg)

    mock_bot.send_message.assert_awaited_once()
    mock_bot.send_photo.assert_awaited_once_with(
        chat_id=CHAT_ID,
        photo="https://img/1.jpg",
        caption=None,
    )


async def test_send_video_success_uses_send_video(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    tg, mock_bot = _make_target()
    fake_video = tmp_path / "video.mp4"
    fake_video.write_bytes(b"fake-mp4-data")

    @asynccontextmanager
    async def fake_downloaded_video(urls, direct_url=None, **kwargs):
        yield fake_video

    monkeypatch.setattr(target_module, "downloaded_video", fake_downloaded_video)

    msg = UnifiedMessage(
        sender_name="Мария",
        text="Классное видео",
        videos=[
            VideoAttachment(
                title="Котик",
                url="https://vk.com/video1_2",
                preview_url="https://img/prev.jpg",
            )
        ],
    )

    await tg.send(CHAT_ID, msg)

    mock_bot.send_video.assert_awaited_once()
    call_kwargs = mock_bot.send_video.call_args.kwargs
    assert call_kwargs["chat_id"] == CHAT_ID
    assert call_kwargs["caption"] == "<b>Мария</b>\nКлассное видео"
    assert call_kwargs["supports_streaming"] is True


async def test_send_video_fallback_to_preview_and_link(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tg, mock_bot = _make_target()

    @asynccontextmanager
    async def fake_downloaded_video(urls, direct_url=None, **kwargs):
        yield None

    monkeypatch.setattr(target_module, "downloaded_video", fake_downloaded_video)

    msg = UnifiedMessage(
        sender_name="Мария",
        text="",
        videos=[
            VideoAttachment(
                title="Длинный фильм",
                url="https://vk.com/video-1_2",
                preview_url="https://img/prev.jpg",
            )
        ],
    )

    await tg.send(CHAT_ID, msg)

    mock_bot.send_video.assert_not_awaited()
    mock_bot.send_photo.assert_awaited_once()
    call_kwargs = mock_bot.send_photo.call_args.kwargs
    assert call_kwargs["photo"] == "https://img/prev.jpg"
    assert "https://vk.com/video-1_2" in call_kwargs["caption"]
    assert "Длинный фильм" in call_kwargs["caption"]


async def test_send_wall_post_only_includes_sender_header_and_photo() -> None:
    tg, mock_bot = _make_target()
    msg = UnifiedMessage(
        sender_name="Захар",
        text="",
        posts=[
            WallPost(
                author="Новости",
                text="Вышел релиз!",
                url="https://vk.com/wall-100_200",
                photos=[PhotoAttachment(url="https://img/post.jpg")],
            )
        ],
    )

    await tg.send(CHAT_ID, msg)

    mock_bot.send_photo.assert_awaited_once()
    call_kwargs = mock_bot.send_photo.call_args.kwargs
    assert call_kwargs["photo"] == "https://img/post.jpg"
    assert "<b>Захар</b>" in call_kwargs["caption"]
    assert "https://vk.com/wall-100_200" in call_kwargs["caption"]
    assert "Вышел релиз!" in call_kwargs["caption"]


async def test_send_forwarded_messages_and_reply() -> None:
    tg, mock_bot = _make_target()
    msg = UnifiedMessage(
        sender_name="Захар",
        text="Посмотрите",
        reply_to=ReplyContext(sender_name="Анна", text="Что там?"),
        forwarded_messages=[
            ForwardedMessage(
                sender_name="Пётр",
                text="Важная новость",
            )
        ],
    )

    await tg.send(CHAT_ID, msg)

    assert mock_bot.send_message.await_count == 2
    first_text = mock_bot.send_message.call_args_list[0].kwargs["text"]
    second_text = mock_bot.send_message.call_args_list[1].kwargs["text"]
    assert "<blockquote>↩️ <b>Анна:</b> Что там?</blockquote>" in first_text
    assert "Посмотрите" in first_text
    assert "↪️ <b>Пётр</b>" in second_text
    assert "Важная новость" in second_text


async def test_send_retries_on_flood_wait_and_network_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tg, mock_bot = _make_target()
    sleep_mock = AsyncMock()
    monkeypatch.setattr(target_module.asyncio, "sleep", sleep_mock)

    method = SendMessage(chat_id=CHAT_ID, text="Привет")
    mock_bot.send_message.side_effect = [
        TelegramRetryAfter(method=method, message="FloodWait", retry_after=2),
        TelegramNetworkError(method=method, message="Temporary disconnect"),
        None,
    ]

    await tg.send(CHAT_ID, UnifiedMessage(sender_name="Захар", text="Привет"))

    assert mock_bot.send_message.await_count == 3
    assert sleep_mock.await_count == 2
