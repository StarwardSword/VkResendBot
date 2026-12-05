from __future__ import annotations

import asyncio

from aiogram import Bot as TelegramBot
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from loguru import logger
from vkbottle.bot import Bot as VKBot

from src.adapters.telegram.source import TelegramSource
from src.adapters.telegram.target import TelegramTarget
from src.adapters.vk.source import VKSource
from src.adapters.vk.target import VKTarget
from src.config import load_config
from src.core.bridge import BoundRoute, Bridge
from src.core.interfaces import BaseSource, BaseTarget
from src.core.models import PlatformType
from src.logging_setup import setup_logging


async def run_bot() -> None:
    config = load_config()
    setup_logging(config.log_level)

    vk_source_ids = {r.source.chat_id for r in config.routes if r.source.type == "vk"}
    tg_source_ids = {
        r.source.chat_id for r in config.routes if r.source.type == "telegram"
    }
    need_vk_target = any(r.target.type == "vk" for r in config.routes)
    need_tg_target = any(r.target.type == "telegram" for r in config.routes)

    vk_bot: VKBot | None = None
    if vk_source_ids or need_vk_target:
        assert config.vk_token is not None
        vk_bot = VKBot(token=config.vk_token.get_secret_value())

    tg_bot: TelegramBot | None = None
    if tg_source_ids or need_tg_target:
        assert config.telegram_token is not None
        tg_bot = TelegramBot(
            token=config.telegram_token.get_secret_value(),
            default=DefaultBotProperties(parse_mode=ParseMode.HTML),
        )

    sources: list[BaseSource] = []
    if vk_source_ids and vk_bot is not None:
        sources.append(VKSource(source_peer_ids=vk_source_ids, bot=vk_bot))
    if tg_source_ids and tg_bot is not None:
        sources.append(TelegramSource(bot=tg_bot, source_chat_ids=tg_source_ids))

    targets: dict[PlatformType, BaseTarget] = {}
    if need_vk_target and vk_bot is not None:
        targets["vk"] = VKTarget(api=vk_bot.api)
    if need_tg_target and tg_bot is not None:
        targets["telegram"] = TelegramTarget(
            bot=tg_bot,
            ytdlp_cookies_file=config.ytdlp_cookies_file,
            ytdlp_cookies_from_browser=config.ytdlp_cookies_from_browser,
        )

    bound_routes = [
        BoundRoute(
            name=route.name,
            source=route.source,
            target=route.target,
            adapter=targets[route.target.type],
        )
        for route in config.routes
    ]

    bridge = Bridge(sources=sources, routes=bound_routes)
    try:
        await bridge.run()
    finally:
        if tg_bot is not None:
            await tg_bot.session.close()
        if vk_bot is not None:
            try:
                await vk_bot.api.http_client.close()
            except Exception:
                logger.debug("Сессия VK HTTP-клиента уже закрыта")


def main() -> None:
    try:
        asyncio.run(run_bot())
    except KeyboardInterrupt:
        logger.info("Получен сигнал прерывания, бот остановлен.")


if __name__ == "__main__":
    main()
