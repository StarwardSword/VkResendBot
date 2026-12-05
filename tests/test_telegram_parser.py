from __future__ import annotations

from types import SimpleNamespace

from src.adapters.telegram.parser import (
    TELEGRAM_BOT_API_MAX_DOWNLOAD_BYTES,
    parse_telegram_messages,
)


class FakeTelegramBot:
    def __init__(self, files: dict[str, bytes]) -> None:
        self._files = files

    async def download(self, file_id: str, destination) -> None:  # type: ignore[no-untyped-def]
        if file_id not in self._files:
            raise RuntimeError("file not found")
        destination.write(self._files[file_id])


async def test_parse_telegram_text_with_reply_and_channel_forward() -> None:
    bot = FakeTelegramBot({})
    msg = SimpleNamespace(
        from_user=SimpleNamespace(id=1, first_name="Иван", last_name="Петров", username="ivan"),
        sender_chat=None,
        text="Посмотрите новость!",
        caption=None,
        photo=None,
        video=None,
        reply_to_message=SimpleNamespace(
            from_user=SimpleNamespace(id=2, first_name="Анна", last_name="", username=None),
            sender_chat=None,
            text="Что нового?",
            caption=None,
            photo=None,
            video=None,
        ),
        forward_origin=SimpleNamespace(
            type="channel",
            chat=SimpleNamespace(title="Новости Python", username="python_news"),
            message_id=42,
        ),
    )

    unified = await parse_telegram_messages([msg], bot)

    assert unified.sender_name == "Иван Петров"
    assert unified.text == "Посмотрите новость!"
    assert unified.reply_to is not None
    assert unified.reply_to.sender_name == "Анна"
    assert unified.reply_to.text == "Что нового?"
    assert unified.forwarded_from == "Канал «Новости Python»"
    assert unified.forwarded_url == "https://t.me/python_news/42"


async def test_parse_telegram_album_photos() -> None:
    bot = FakeTelegramBot({"f1_hi": b"jpg1", "f2_hi": b"jpg2"})
    m1 = SimpleNamespace(
        from_user=SimpleNamespace(id=1, first_name="Олег", last_name="", username=None),
        sender_chat=None,
        text=None,
        caption="Фотки с поездки",
        photo=[SimpleNamespace(file_id="f1_lo"), SimpleNamespace(file_id="f1_hi")],
        video=None,
        reply_to_message=None,
        forward_origin=None,
    )
    m2 = SimpleNamespace(
        from_user=SimpleNamespace(id=1, first_name="Олег", last_name="", username=None),
        sender_chat=None,
        text=None,
        caption=None,
        photo=[SimpleNamespace(file_id="f2_hi")],
        video=None,
        reply_to_message=None,
        forward_origin=None,
    )

    unified = await parse_telegram_messages([m1, m2], bot)

    assert unified.sender_name == "Олег"
    assert unified.text == "Фотки с поездки"
    assert [p.data for p in unified.photos] == [b"jpg1", b"jpg2"]


async def test_parse_telegram_video_within_limit_and_too_large() -> None:
    bot = FakeTelegramBot({"vid_small": b"mp4bytes", "thumb_big": b"thumbjpg"})
    small_msg = SimpleNamespace(
        from_user=SimpleNamespace(id=1, first_name="Мария", last_name="", username=None),
        sender_chat=None,
        text=None,
        caption="",
        photo=None,
        video=SimpleNamespace(
            file_id="vid_small",
            file_name="clip.mp4",
            file_size=1024,
            thumbnail=None,
        ),
        reply_to_message=None,
        forward_origin=None,
    )
    large_msg = SimpleNamespace(
        from_user=SimpleNamespace(id=1, first_name="Мария", last_name="", username=None),
        sender_chat=None,
        text=None,
        caption="",
        photo=None,
        video=SimpleNamespace(
            file_id="vid_big",
            file_name="movie.mp4",
            file_size=TELEGRAM_BOT_API_MAX_DOWNLOAD_BYTES + 1,
            thumbnail=SimpleNamespace(file_id="thumb_big"),
        ),
        reply_to_message=None,
        forward_origin=None,
    )

    u_small = await parse_telegram_messages([small_msg], bot)
    assert len(u_small.videos) == 1
    assert u_small.videos[0].data == b"mp4bytes"
    assert u_small.videos[0].too_large is False

    u_large = await parse_telegram_messages([large_msg], bot)
    assert len(u_large.videos) == 1
    assert u_large.videos[0].data is None
    assert u_large.videos[0].too_large is True
    assert u_large.videos[0].preview_data == b"thumbjpg"
