from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from typing import TypeVar

import aiohttp
from aiogram import Bot
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.exceptions import (
    TelegramBadRequest,
    TelegramNetworkError,
    TelegramRetryAfter,
)
from aiogram.types import BufferedInputFile, FSInputFile
from aiogram.utils.media_group import MediaGroupBuilder
from loguru import logger

from src.adapters.telegram.formatter import (
    TELEGRAM_MAX_CAPTION_LENGTH,
    TELEGRAM_MAX_MEDIA_GROUP_SIZE,
    TELEGRAM_MAX_TEXT_LENGTH,
    format_forwarded_message,
    format_text_message,
    format_video_fallback,
    format_wall_post,
    split_text,
)
from src.adapters.vk.video_downloader import downloaded_video
from src.core.interfaces import BaseTarget
from src.core.models import (
    ForwardedMessage,
    PhotoAttachment,
    ReplyContext,
    UnifiedMessage,
    VideoAttachment,
    WallPost,
)

T = TypeVar("T")
MAX_TELEGRAM_RETRIES = 3


class TelegramTarget(BaseTarget):
    """Получатель сообщений для групповых чатов Telegram (aiogram v3)."""

    def __init__(
        self,
        bot: Bot | None = None,
        token: str | None = None,
        ytdlp_cookies_file: str | None = None,
        ytdlp_cookies_from_browser: str | None = None,
    ) -> None:
        if bot is not None:
            self._bot = bot
            self._owns_bot = False
        elif token:
            self._bot = Bot(
                token=token,
                default=DefaultBotProperties(parse_mode=ParseMode.HTML),
            )
            self._owns_bot = True
        else:
            raise ValueError("TelegramTarget требует bot или token")

        self._ytdlp_cookies_file = ytdlp_cookies_file
        self._ytdlp_cookies_from_browser = ytdlp_cookies_from_browser

    async def send(self, chat_id: int, message: UnifiedMessage) -> None:
        has_own_content = bool(message.text.strip() or message.photos or message.videos)
        header_sent = False

        if has_own_content:
            await self._send_block(
                chat_id=chat_id,
                sender_name=message.sender_name,
                formatted_text=format_text_message(message),
                photos=message.photos,
                videos=message.videos,
            )
            header_sent = True

        for post in message.posts:
            await self._send_wall_post(
                chat_id=chat_id,
                post=post,
                sender_name=None if header_sent else message.sender_name,
                fallback_sender_name=message.sender_name,
            )
            header_sent = True

        for fwd in message.forwarded_messages:
            if not fwd.has_content:
                continue
            await self._send_forwarded_message(
                chat_id=chat_id,
                fwd=fwd,
                outer_sender_name=None if header_sent else message.sender_name,
                reply_to=None if header_sent else message.reply_to,
                fallback_sender_name=fwd.sender_name,
                depth=0,
            )
            header_sent = True

        self._log_sent(chat_id, message)

    async def _send_forwarded_message(
        self,
        chat_id: int,
        fwd: ForwardedMessage,
        outer_sender_name: str | None,
        reply_to: ReplyContext | None,
        fallback_sender_name: str,
        depth: int,
    ) -> None:
        has_own = bool(fwd.text.strip() or fwd.photos or fwd.videos)
        fwd_header_sent = False

        if has_own or (not fwd.posts and not fwd.forwarded_messages):
            formatted = format_forwarded_message(
                fwd,
                outer_sender_name=outer_sender_name,
                reply_to=reply_to,
                depth=depth,
            )
            await self._send_block(
                chat_id=chat_id,
                sender_name=fallback_sender_name,
                formatted_text=formatted,
                photos=fwd.photos,
                videos=fwd.videos,
            )
            fwd_header_sent = True

        for post in fwd.posts:
            post_sender = (
                None
                if fwd_header_sent
                else (
                    f"{outer_sender_name} ↪️ {fwd.sender_name}"
                    if outer_sender_name
                    else f"↪️ {fwd.sender_name}"
                )
            )
            await self._send_wall_post(
                chat_id=chat_id,
                post=post,
                sender_name=post_sender,
                fallback_sender_name=fwd.sender_name,
            )
            fwd_header_sent = True

        for nested in fwd.forwarded_messages:
            if not nested.has_content:
                continue
            await self._send_forwarded_message(
                chat_id=chat_id,
                fwd=nested,
                outer_sender_name=None if fwd_header_sent else outer_sender_name,
                reply_to=None if fwd_header_sent else reply_to,
                fallback_sender_name=nested.sender_name,
                depth=depth + 1,
            )
            fwd_header_sent = True

    async def _send_block(
        self,
        chat_id: int,
        sender_name: str,
        formatted_text: str,
        photos: list[PhotoAttachment],
        videos: list[VideoAttachment],
    ) -> None:
        has_media = bool(photos or videos)
        header_sent = False

        if not has_media:
            await self._send_text(chat_id, formatted_text)
            return

        caption_for_media: str | None = None
        if len(formatted_text) <= TELEGRAM_MAX_CAPTION_LENGTH:
            caption_for_media = formatted_text
        else:
            await self._send_text(chat_id, formatted_text)
            header_sent = True

        if photos:
            await self._send_photos(chat_id, photos, caption=caption_for_media)
            header_sent = True
            caption_for_media = None

        if videos:
            if not header_sent and caption_for_media and len(videos) > 1:
                await self._send_text(chat_id, caption_for_media)
                header_sent = True
                caption_for_media = None

            for video in videos:
                await self._send_video(
                    chat_id=chat_id,
                    sender_name=sender_name,
                    video=video,
                    caption=caption_for_media,
                    include_header_in_fallback=not header_sent,
                )
                header_sent = True
                caption_for_media = None

    async def _send_wall_post(
        self,
        chat_id: int,
        post: WallPost,
        sender_name: str | None,
        fallback_sender_name: str,
    ) -> None:
        formatted_post = format_wall_post(post, sender_name=sender_name)
        await self._send_block(
            chat_id=chat_id,
            sender_name=fallback_sender_name,
            formatted_text=formatted_post,
            photos=post.photos,
            videos=post.videos,
        )

    async def _call_with_retry(
        self,
        func: Callable[..., Awaitable[T]],
        *args: object,
        **kwargs: object,
    ) -> T:
        """Выполняет запрос к Telegram API с обработкой FloodWait и кратковременных сетевых сбоев."""
        for attempt in range(1, MAX_TELEGRAM_RETRIES + 1):
            try:
                return await func(*args, **kwargs)
            except TelegramRetryAfter as exc:
                if attempt == MAX_TELEGRAM_RETRIES:
                    raise
                delay = exc.retry_after + 1
                logger.warning(
                    "Telegram FloodWait: жду {} с перед повтором (попытка {}/{})",
                    delay,
                    attempt,
                    MAX_TELEGRAM_RETRIES,
                )
                await asyncio.sleep(delay)
            except TelegramNetworkError as exc:
                if attempt == MAX_TELEGRAM_RETRIES:
                    raise
                delay = 2 * attempt
                logger.warning(
                    "Сетевая ошибка Telegram ({}): повтор через {} с (попытка {}/{})",
                    exc,
                    delay,
                    attempt,
                    MAX_TELEGRAM_RETRIES,
                )
                await asyncio.sleep(delay)
        raise RuntimeError("Недостижимое состояние в _call_with_retry")

    async def _send_text(self, chat_id: int, text: str) -> None:
        for chunk in split_text(text, max_length=TELEGRAM_MAX_TEXT_LENGTH):
            await self._call_with_retry(
                self._bot.send_message,
                chat_id=chat_id,
                text=chunk,
            )

    async def _download_bytes(self, url: str) -> bytes | None:
        try:
            timeout = aiohttp.ClientTimeout(total=30)
            async with aiohttp.ClientSession(timeout=timeout) as session:
                async with session.get(url) as resp:
                    if resp.status == 200:
                        return await resp.read()
        except Exception as exc:
            logger.warning("Не удалось скачать изображение {}: {}", url, exc)
        return None

    async def _send_single_photo(
        self,
        chat_id: int,
        photo: PhotoAttachment,
        caption: str | None = None,
    ) -> None:
        if photo.data is not None:
            await self._call_with_retry(
                self._bot.send_photo,
                chat_id=chat_id,
                photo=BufferedInputFile(photo.data, filename=photo.filename),
                caption=caption,
            )
            return

        assert photo.url is not None
        try:
            await self._call_with_retry(
                self._bot.send_photo,
                chat_id=chat_id,
                photo=photo.url,
                caption=caption,
            )
        except TelegramBadRequest:
            data = await self._download_bytes(photo.url)
            if data is None:
                raise
            await self._call_with_retry(
                self._bot.send_photo,
                chat_id=chat_id,
                photo=BufferedInputFile(data, filename=photo.filename),
                caption=caption,
            )

    async def _send_photos(
        self,
        chat_id: int,
        photos: list[PhotoAttachment],
        caption: str | None = None,
    ) -> None:
        for batch_idx in range(0, len(photos), TELEGRAM_MAX_MEDIA_GROUP_SIZE):
            batch = photos[batch_idx : batch_idx + TELEGRAM_MAX_MEDIA_GROUP_SIZE]
            batch_caption = caption if batch_idx == 0 else None

            if len(batch) == 1:
                await self._send_single_photo(chat_id, batch[0], caption=batch_caption)
                continue

            builder = MediaGroupBuilder(caption=batch_caption)
            for idx, photo in enumerate(batch):
                if photo.data is not None:
                    builder.add_photo(
                        media=BufferedInputFile(
                            photo.data, filename=photo.filename or f"photo_{idx}.jpg"
                        )
                    )
                elif photo.url:
                    builder.add_photo(media=photo.url)

            try:
                await self._call_with_retry(
                    self._bot.send_media_group,
                    chat_id=chat_id,
                    media=builder.build(),
                )
            except TelegramBadRequest:
                logger.warning(
                    "Telegram отклонил альбом по URL, пробую скачать фото локально"
                )
                fallback_builder = MediaGroupBuilder(caption=batch_caption)
                added = 0
                for idx, photo in enumerate(batch):
                    data = photo.data or (
                        await self._download_bytes(photo.url) if photo.url else None
                    )
                    if data:
                        fallback_builder.add_photo(
                            media=BufferedInputFile(data, filename=f"photo_{idx}.jpg")
                        )
                        added += 1
                if added > 0:
                    await self._call_with_retry(
                        self._bot.send_media_group,
                        chat_id=chat_id,
                        media=fallback_builder.build(),
                    )

    async def _send_video(
        self,
        chat_id: int,
        sender_name: str,
        video: VideoAttachment,
        caption: str | None,
        include_header_in_fallback: bool,
    ) -> None:
        if video.data is not None:
            try:
                await self._call_with_retry(
                    self._bot.send_video,
                    chat_id=chat_id,
                    video=BufferedInputFile(video.data, filename=video.filename),
                    caption=caption,
                    supports_streaming=True,
                )
                return
            except Exception as exc:
                logger.warning(
                    "Ошибка отправки бинарного видео '{}' в Telegram ({}), фоллбэк",
                    video.title,
                    exc,
                )

        candidate_urls = video.download_urls or ([video.url] if video.url else [])
        if candidate_urls or video.direct_url:
            async with downloaded_video(
                candidate_urls,
                direct_url=video.direct_url,
                cookies_file=self._ytdlp_cookies_file,
                cookies_from_browser=self._ytdlp_cookies_from_browser,
            ) as video_path:
                if video_path is not None:
                    try:
                        await self._call_with_retry(
                            self._bot.send_video,
                            chat_id=chat_id,
                            video=FSInputFile(video_path),
                            caption=caption,
                            supports_streaming=True,
                        )
                        return
                    except Exception as exc:
                        logger.warning(
                            "Ошибка отправки видеофайла {} в Telegram ({}), фоллбэк на ссылку",
                            video.url,
                            exc,
                        )

        # Фоллбэк: превью + название + прямая ссылка / пометка
        fallback_text = format_video_fallback(
            sender_name=sender_name,
            video=video,
            include_header=include_header_in_fallback and not caption,
        )
        if caption:
            combined = f"{caption}\n{fallback_text}"
            if len(combined) <= TELEGRAM_MAX_CAPTION_LENGTH:
                fallback_text = combined
            else:
                await self._send_text(chat_id, caption)

        if video.preview_data is not None or video.preview_url:
            try:
                preview_photo = PhotoAttachment(
                    url=video.preview_url,
                    data=video.preview_data,
                    filename="preview.jpg",
                )
                await self._send_single_photo(
                    chat_id, preview_photo, caption=fallback_text
                )
                return
            except Exception as exc:
                logger.warning(
                    "Не удалось отправить превью видео {} ({}), шлю только текст",
                    video.url or video.title,
                    exc,
                )

        await self._send_text(chat_id, fallback_text)

    def _log_sent(self, chat_id: int, message: UnifiedMessage) -> None:
        logger.info(
            "Сообщение от '{}' отправлено в Telegram chat_id={} (фото={}, видео={}, посты={}, пересланные={})",
            message.sender_name,
            chat_id,
            len(message.photos),
            len(message.videos),
            len(message.posts),
            len(message.forwarded_messages),
        )

    async def close(self) -> None:
        if self._owns_bot:
            await self._bot.session.close()
