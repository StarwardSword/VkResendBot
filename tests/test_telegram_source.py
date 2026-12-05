from __future__ import annotations

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

from src.adapters.telegram.source import TelegramSource
from src.core.models import Endpoint, UnifiedMessage


class FakeTelegramBot:
    async def download(self, file_id: str, destination) -> None:  # type: ignore[no-untyped-def]
        destination.write(f"bytes-{file_id}".encode())


async def test_telegram_source_filters_chat_and_bots() -> None:
    bot = FakeTelegramBot()
    source = TelegramSource(bot=bot, source_chat_ids={-1001}, media_group_timeout=0.05)  # type: ignore[arg-type]
    handler = AsyncMock()
    source._handler = handler

    wrong_chat_msg = SimpleNamespace(
        message_id=1,
        chat=SimpleNamespace(id=-9999),
        from_user=SimpleNamespace(id=10, is_bot=False, first_name="Иван", last_name="", username=None),
        sender_chat=None,
        media_group_id=None,
        text="Привет",
        caption=None,
        photo=None,
        video=None,
        reply_to_message=None,
        forward_origin=None,
    )
    bot_msg = SimpleNamespace(
        message_id=2,
        chat=SimpleNamespace(id=-1001),
        from_user=SimpleNamespace(id=99, is_bot=True, first_name="Bot", last_name="", username=None),
        sender_chat=None,
        media_group_id=None,
        text="Эхо",
        caption=None,
        photo=None,
        video=None,
        reply_to_message=None,
        forward_origin=None,
    )
    valid_msg = SimpleNamespace(
        message_id=3,
        chat=SimpleNamespace(id=-1001),
        from_user=SimpleNamespace(id=10, is_bot=False, first_name="Иван", last_name="", username=None),
        sender_chat=None,
        media_group_id=None,
        text="Нормальное сообщение",
        caption=None,
        photo=None,
        video=None,
        reply_to_message=None,
        forward_origin=None,
    )

    await source._handle_incoming_message(wrong_chat_msg)  # type: ignore[arg-type]
    await source._handle_incoming_message(bot_msg)  # type: ignore[arg-type]
    await source._handle_incoming_message(valid_msg)  # type: ignore[arg-type]

    handler.assert_awaited_once()
    ep, unified = handler.call_args.args
    assert ep == Endpoint(type="telegram", chat_id=-1001)
    assert isinstance(unified, UnifiedMessage)
    assert unified.text == "Нормальное сообщение"


async def test_telegram_source_buffers_media_group() -> None:
    bot = FakeTelegramBot()
    source = TelegramSource(bot=bot, source_chat_ids={-1001}, media_group_timeout=0.05)  # type: ignore[arg-type]
    handler = AsyncMock()
    source._handler = handler

    m2 = SimpleNamespace(
        message_id=11,
        chat=SimpleNamespace(id=-1001),
        from_user=SimpleNamespace(id=10, is_bot=False, first_name="Анна", last_name="", username=None),
        sender_chat=None,
        media_group_id="grp-1",
        text=None,
        caption=None,
        photo=[SimpleNamespace(file_id="p2")],
        video=None,
        reply_to_message=None,
        forward_origin=None,
    )
    m1 = SimpleNamespace(
        message_id=10,
        chat=SimpleNamespace(id=-1001),
        from_user=SimpleNamespace(id=10, is_bot=False, first_name="Анна", last_name="", username=None),
        sender_chat=None,
        media_group_id="grp-1",
        text=None,
        caption="Альбом",
        photo=[SimpleNamespace(file_id="p1")],
        video=None,
        reply_to_message=None,
        forward_origin=None,
    )

    await source._handle_incoming_message(m2)  # type: ignore[arg-type]
    await source._handle_incoming_message(m1)  # type: ignore[arg-type]
    await asyncio.sleep(0.12)

    handler.assert_awaited_once()
    ep, unified = handler.call_args.args
    assert ep == Endpoint(type="telegram", chat_id=-1001)
    assert unified.text == "Альбом"
    # Сортировка по message_id: сначала p1 (id=10), потом p2 (id=11)
    assert [p.data for p in unified.photos] == [b"bytes-p1", b"bytes-p2"]
