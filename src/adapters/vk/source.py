from __future__ import annotations

from collections.abc import Iterable

from loguru import logger
from vkbottle.bot import Bot, Message

from src.adapters.vk.parser import collect_message_author_ids, parse_vk_message
from src.core.interfaces import BaseSource, MessageHandler
from src.core.models import Endpoint


class VKSource(BaseSource):
    """Источник сообщений из групповых чатов ВКонтакте (Bots Long Poll API)."""

    def __init__(
        self,
        source_peer_ids: Iterable[int],
        bot: Bot | None = None,
        token: str | None = None,
    ) -> None:
        if bot is not None:
            self._bot = bot
            self._owns_bot = False
        elif token:
            self._bot = Bot(token=token)
            self._owns_bot = True
        else:
            raise ValueError("VKSource требует bot или token")

        self._source_peer_ids = set(source_peer_ids)
        self._sender_cache: dict[int, str] = {}
        self._handler: MessageHandler | None = None
        self._bot_group_id: int | None = None

        self._register_handlers()

    def _register_handlers(self) -> None:
        @self._bot.on.message()
        async def _on_message(message: Message) -> None:
            await self._handle_incoming_message(message)

    async def _handle_incoming_message(self, message: Message) -> None:
        if message.peer_id not in self._source_peer_ids:
            logger.debug(
                "Пропущено сообщение VK из peer_id={} (активные peer_id={})",
                message.peer_id,
                sorted(self._source_peer_ids),
            )
            return

        if self._bot_group_id is not None and message.from_id == -self._bot_group_id:
            logger.debug(
                "Пропущено собственное сообщение бота VK (from_id={})",
                message.from_id,
            )
            return

        if self._handler is None:
            return

        try:
            sender_name = await self._resolve_sender_name(message.from_id)
            related_ids = collect_message_author_ids(message)
            author_names: dict[int, str] = {}
            for author_id in related_ids:
                author_names[author_id] = await self._resolve_sender_name(author_id)

            unified = parse_vk_message(
                message,
                sender_name=sender_name,
                author_names=author_names,
            )
            endpoint = Endpoint(type="vk", chat_id=message.peer_id)
            await self._handler(endpoint, unified)
        except Exception:
            logger.exception(
                "Ошибка при обработке входящего сообщения VK (id={})",
                message.id,
            )

    async def _resolve_own_group_id(self) -> None:
        """Определяет ID сообщества текущего бота для фильтрации собственных сообщений."""
        try:
            groups_resp = await self._bot.api.groups.get_by_id()
            groups = getattr(groups_resp, "groups", None) or groups_resp
            if isinstance(groups, list) and groups and getattr(groups[0], "id", None):
                self._bot_group_id = int(groups[0].id)
                logger.debug("Определён group_id бота VK: {}", self._bot_group_id)
        except Exception:
            logger.debug("Не удалось определить собственный group_id бота VK")

    async def _resolve_sender_name(self, from_id: int) -> str:
        """Возвращает имя пользователя или название сообщества с кэшированием."""
        if from_id in self._sender_cache:
            return self._sender_cache[from_id]

        name = f"Сообщество {abs(from_id)}" if from_id < 0 else f"Пользователь {from_id}"
        try:
            if from_id > 0:
                users = await self._bot.api.users.get(user_ids=[from_id])
                if users:
                    user = users[0]
                    full_name = f"{user.first_name} {user.last_name}".strip()
                    if full_name:
                        name = full_name
            elif from_id < 0:
                groups_resp = await self._bot.api.groups.get_by_id(
                    group_id=str(abs(from_id))
                )
                groups = getattr(groups_resp, "groups", None) or groups_resp
                if (
                    isinstance(groups, list)
                    and groups
                    and getattr(groups[0], "name", None)
                ):
                    name = groups[0].name
        except Exception:
            logger.warning("Не удалось получить имя отправителя VK from_id={}", from_id)

        self._sender_cache[from_id] = name
        return name

    async def start(self, handler: MessageHandler) -> None:
        self._handler = handler
        await self._resolve_own_group_id()
        logger.info(
            "Запуск VKSource для peer_ids={}",
            sorted(self._source_peer_ids),
        )
        await self._bot.run_polling()

    async def stop(self) -> None:
        self._bot.polling.stop = True
        if self._owns_bot:
            try:
                await self._bot.api.http_client.close()
            except Exception:
                logger.debug("Сессия VK HTTP-клиента уже закрыта")
