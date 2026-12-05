from __future__ import annotations

import asyncio
from collections.abc import Iterable

from aiogram import Bot, Dispatcher
from aiogram.types import Message
from loguru import logger

from src.adapters.telegram.parser import parse_telegram_messages
from src.core.interfaces import BaseSource, MessageHandler
from src.core.models import Endpoint

DEFAULT_MEDIA_GROUP_TIMEOUT = 0.7


class TelegramSource(BaseSource):
    """Источник сообщений из групповых чатов Telegram (aiogram v3 polling)."""

    def __init__(
        self,
        bot: Bot,
        source_chat_ids: Iterable[int],
        media_group_timeout: float = DEFAULT_MEDIA_GROUP_TIMEOUT,
    ) -> None:
        self._bot = bot
        self._source_chat_ids = set(source_chat_ids)
        self._media_group_timeout = media_group_timeout
        self._dp = Dispatcher()
        self._handler: MessageHandler | None = None

        self._media_groups: dict[tuple[int, str], list[Message]] = {}
        self._media_group_tasks: dict[tuple[int, str], asyncio.Task[None]] = {}

        self._register_handlers()

    def _register_handlers(self) -> None:
        @self._dp.message()
        async def _on_message(message: Message) -> None:
            await self._handle_incoming_message(message)

    async def _handle_incoming_message(self, message: Message) -> None:
        chat_id = message.chat.id
        if chat_id not in self._source_chat_ids:
            logger.debug(
                "Пропущено сообщение Telegram из chat_id={} (активные chat_id={})",
                chat_id,
                sorted(self._source_chat_ids),
            )
            return

        if message.from_user is not None and message.from_user.is_bot:
            logger.debug(
                "Пропущено сообщение от бота в Telegram chat_id={} (bot_id={})",
                chat_id,
                message.from_user.id,
            )
            return

        if self._handler is None:
            return

        if message.media_group_id:
            key = (chat_id, message.media_group_id)
            self._media_groups.setdefault(key, []).append(message)
            existing_task = self._media_group_tasks.get(key)
            if existing_task is not None:
                existing_task.cancel()
            self._media_group_tasks[key] = asyncio.create_task(
                self._flush_media_group_later(key)
            )
            return

        await self._dispatch_messages(chat_id, [message])

    async def _flush_media_group_later(self, key: tuple[int, str]) -> None:
        try:
            await asyncio.sleep(self._media_group_timeout)
        except asyncio.CancelledError:
            return

        messages = self._media_groups.pop(key, [])
        self._media_group_tasks.pop(key, None)
        if not messages:
            return

        messages.sort(key=lambda m: m.message_id)
        await self._dispatch_messages(key[0], messages)

    async def _dispatch_messages(self, chat_id: int, messages: list[Message]) -> None:
        if self._handler is None:
            return
        try:
            unified = await parse_telegram_messages(messages, self._bot)
            endpoint = Endpoint(type="telegram", chat_id=chat_id)
            await self._handler(endpoint, unified)
        except Exception:
            logger.exception(
                "Ошибка при обработке входящего сообщения Telegram (chat_id={}, message_id={})",
                chat_id,
                messages[0].message_id if messages else None,
            )

    async def start(self, handler: MessageHandler) -> None:
        self._handler = handler
        logger.info(
            "Запуск TelegramSource для chat_ids={}",
            sorted(self._source_chat_ids),
        )
        await self._dp.start_polling(self._bot, handle_signals=False)

    async def stop(self) -> None:
        for task in list(self._media_group_tasks.values()):
            task.cancel()
        self._media_group_tasks.clear()
        self._media_groups.clear()

        try:
            await self._dp.stop_polling()
        except RuntimeError:
            logger.debug("Polling TelegramSource уже остановлен")
