from __future__ import annotations

import asyncio
from collections import defaultdict
from dataclasses import dataclass

from loguru import logger

from src.core.interfaces import BaseSource, BaseTarget
from src.core.models import Endpoint, UnifiedMessage


@dataclass(frozen=True)
class BoundRoute:
    """Маршрут, привязанный к конкретному адаптеру-получателю."""

    name: str
    source: Endpoint
    target: Endpoint
    adapter: BaseTarget


class Bridge:
    """Маршрутизирует входящие сообщения от источников к целевым чатам по таблице routes."""

    def __init__(
        self,
        sources: list[BaseSource],
        routes: list[BoundRoute],
    ) -> None:
        self._sources = sources
        self._routes = routes
        self._route_map: dict[Endpoint, list[BoundRoute]] = defaultdict(list)
        for route in routes:
            self._route_map[route.source].append(route)

    async def handle_message(self, source: Endpoint, message: UnifiedMessage) -> None:
        """Пересылает сообщение по всем маршрутам, соответствующим source."""
        if not message.has_content:
            logger.debug(
                "Пропущено пустое сообщение от {} из {}:{} (нет поддерживаемого контента)",
                message.sender_name,
                source.type,
                source.chat_id,
            )
            return

        matched_routes = self._route_map.get(source, [])
        if not matched_routes:
            logger.debug(
                "Нет активных маршрутов для источника {}:{}",
                source.type,
                source.chat_id,
            )
            return

        for route in matched_routes:
            try:
                await route.adapter.send(route.target.chat_id, message)
            except Exception:
                logger.exception(
                    "Ошибка при отправке сообщения по маршруту '{}' ({}:{} -> {}:{})",
                    route.name,
                    route.source.type,
                    route.source.chat_id,
                    route.target.type,
                    route.target.chat_id,
                )

    async def run(self) -> None:
        """Запускает все источники и корректно завершает работу при остановке."""
        logger.info(
            "Запуск моста: источников={}, маршрутов={}",
            len(self._sources),
            len(self._routes),
        )
        for route in self._routes:
            logger.info(
                "Маршрут '{}': {}:{} -> {}:{}",
                route.name,
                route.source.type,
                route.source.chat_id,
                route.target.type,
                route.target.chat_id,
            )
        try:
            await asyncio.gather(
                *(source.start(self.handle_message) for source in self._sources)
            )
        finally:
            await self.shutdown()

    async def shutdown(self) -> None:
        """Останавливает все источники и закрывает уникальные адаптеры-получатели."""
        logger.info("Остановка моста и освобождение ресурсов...")
        for source in self._sources:
            try:
                await source.stop()
            except Exception:
                logger.exception("Ошибка при остановке {}", source.__class__.__name__)

        seen_targets: set[int] = set()
        for route in self._routes:
            target = route.adapter
            if id(target) in seen_targets:
                continue
            seen_targets.add(id(target))
            try:
                await target.close()
            except Exception:
                logger.exception("Ошибка при закрытии {}", target.__class__.__name__)
