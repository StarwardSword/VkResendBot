from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Awaitable, Callable

from src.core.models import Endpoint, UnifiedMessage

MessageHandler = Callable[[Endpoint, UnifiedMessage], Awaitable[None]]


class BaseSource(ABC):
    """Абстрактный источник сообщений (например, VK, Telegram и т.д.)."""

    @abstractmethod
    async def start(self, handler: MessageHandler) -> None:
        """Запускает прослушивание входящих сообщений и передаёт их в handler."""

    @abstractmethod
    async def stop(self) -> None:
        """Корректно останавливает источник и освобождает ресурсы."""


class BaseTarget(ABC):
    """Абстрактный получатель сообщений (например, Telegram, VK и т.д.)."""

    @abstractmethod
    async def send(self, chat_id: int, message: UnifiedMessage) -> None:
        """Отправляет унифицированное сообщение в указанный чат целевой соцсети."""

    @abstractmethod
    async def close(self) -> None:
        """Закрывает сетевые сессии и освобождает ресурсы."""
