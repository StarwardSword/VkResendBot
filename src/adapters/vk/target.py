from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from typing import Any, TypeVar

import aiohttp
from loguru import logger
from vkbottle import API, VKAPIError
from vkbottle.tools import DocMessagesUploader, PhotoMessageUploader

from src.adapters.vk.formatter import (
    VK_MAX_ATTACHMENTS,
    VK_MAX_TEXT_LENGTH,
    format_vk_forwarded_message,
    format_vk_text_message,
    format_vk_video_fallback,
    format_vk_wall_post,
    split_vk_text,
)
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
MAX_VK_RETRIES = 3
RETRYABLE_VK_ERROR_CODES = {6, 10}


class VKTarget(BaseTarget):
    """Получатель сообщений для групповых чатов ВКонтакте (vkbottle)."""

    def __init__(
        self,
        api: API | None = None,
        token: str | None = None,
    ) -> None:
        if api is not None:
            self._api = api
            self._owns_api = False
        elif token:
            self._api = API(token=token)
            self._owns_api = True
        else:
            raise ValueError("VKTarget требует api или token")

        self._photo_uploader = PhotoMessageUploader(self._api)
        self._doc_uploader = DocMessagesUploader(self._api)

    async def send(self, chat_id: int, message: UnifiedMessage) -> None:
        has_own_content = bool(message.text.strip() or message.photos or message.videos)
        header_sent = False

        if has_own_content:
            await self._send_block(
                chat_id=chat_id,
                formatted_text=format_vk_text_message(message),
                photos=message.photos,
                videos=message.videos,
            )
            header_sent = True

        for post in message.posts:
            await self._send_wall_post(
                chat_id=chat_id,
                post=post,
                sender_name=None if header_sent else message.sender_name,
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
        depth: int,
    ) -> None:
        has_own = bool(fwd.text.strip() or fwd.photos or fwd.videos)
        fwd_header_sent = False

        if has_own or (not fwd.posts and not fwd.forwarded_messages):
            formatted = format_vk_forwarded_message(
                fwd,
                outer_sender_name=outer_sender_name,
                reply_to=reply_to,
                depth=depth,
            )
            await self._send_block(
                chat_id=chat_id,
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
                depth=depth + 1,
            )
            fwd_header_sent = True

    async def _send_wall_post(
        self,
        chat_id: int,
        post: WallPost,
        sender_name: str | None,
    ) -> None:
        formatted = format_vk_wall_post(post, sender_name=sender_name)
        await self._send_block(
            chat_id=chat_id,
            formatted_text=formatted,
            photos=post.photos,
            videos=post.videos,
        )

    async def _send_block(
        self,
        chat_id: int,
        formatted_text: str,
        photos: list[PhotoAttachment],
        videos: list[VideoAttachment],
    ) -> None:
        attachments: list[str] = []
        extra_lines: list[str] = []

        for photo in photos:
            att_str = await self._upload_photo(chat_id, photo)
            if att_str:
                attachments.append(att_str)

        for video in videos:
            att_str = await self._upload_video_as_doc(chat_id, video)
            if att_str:
                attachments.append(att_str)
            else:
                extra_lines.append(format_vk_video_fallback(video))
                if video.preview_data is not None or video.preview_url:
                    preview_att = await self._upload_photo(
                        chat_id,
                        PhotoAttachment(
                            url=video.preview_url,
                            data=video.preview_data,
                            filename="preview.jpg",
                        ),
                    )
                    if preview_att:
                        attachments.append(preview_att)

        full_text = formatted_text
        if extra_lines:
            extra_block = "\n".join(extra_lines)
            full_text = f"{full_text}\n{extra_block}" if full_text else extra_block

        text_chunks = split_vk_text(full_text, max_length=VK_MAX_TEXT_LENGTH)
        att_batches = [
            attachments[i : i + VK_MAX_ATTACHMENTS]
            for i in range(0, len(attachments), VK_MAX_ATTACHMENTS)
        ]

        if not text_chunks and not att_batches:
            return

        if not text_chunks:
            for batch in att_batches:
                await self._send_raw(chat_id, message="", attachments=batch)
            return

        first_attachments = att_batches[0] if att_batches else []
        await self._send_raw(chat_id, message=text_chunks[0], attachments=first_attachments)

        for chunk in text_chunks[1:]:
            await self._send_raw(chat_id, message=chunk, attachments=[])

        for batch in att_batches[1:]:
            await self._send_raw(chat_id, message="", attachments=batch)

    async def _send_raw(
        self,
        chat_id: int,
        message: str,
        attachments: list[str],
    ) -> None:
        kwargs: dict[str, Any] = {
            "peer_id": chat_id,
            "random_id": 0,
            "message": message,
        }
        if attachments:
            kwargs["attachment"] = ",".join(attachments)

        await self._call_with_retry(self._api.messages.send, **kwargs)

    async def _download_bytes(self, url: str) -> bytes | None:
        try:
            timeout = aiohttp.ClientTimeout(total=30)
            async with aiohttp.ClientSession(timeout=timeout) as session:
                async with session.get(url) as resp:
                    if resp.status == 200:
                        return await resp.read()
        except Exception as exc:
            logger.warning("Не удалось скачать медиа {} для отправки в VK: {}", url, exc)
        return None

    async def _upload_photo(
        self,
        chat_id: int,
        photo: PhotoAttachment,
    ) -> str | None:
        data = photo.data
        if data is None and photo.url:
            data = await self._download_bytes(photo.url)
        if not data:
            return None

        logger.debug(
            "Загрузка фото в VK (peer_id={}, size={} байт, header={})",
            chat_id,
            len(data),
            data[:8].hex(),
        )

        try:
            return await self._call_with_retry(
                self._photo_uploader.upload,
                data,
                peer_id=chat_id,
            )
        except VKAPIError as exc:
            if exc.code == 15:
                logger.error(
                    "Нет прав у VK_TOKEN для загрузки фото (peer_id={}): добавьте право "
                    "«Фотографии сообщества» (photos) в ключе доступа сообщества. ({})",
                    chat_id,
                    exc,
                )
                return None

            if exc.code == 100:
                logger.warning(
                    "VK отклонил загрузку фото с peer_id={} ({}), пробую с peer_id=0",
                    chat_id,
                    exc,
                )
                try:
                    return await self._call_with_retry(
                        self._photo_uploader.upload,
                        data,
                        peer_id=0,
                    )
                except Exception as retry_exc:
                    logger.warning(
                        "Повторная загрузка фото с peer_id=0 не удалась ({}), "
                        "пробую отправить изображение документом",
                        retry_exc,
                    )
                    try:
                        return await self._call_with_retry(
                            self._doc_uploader.upload,
                            data,
                            peer_id=chat_id,
                            title=photo.filename,
                        )
                    except Exception as doc_exc:
                        logger.warning(
                            "Фоллбэк загрузки фото документом также не удался: {}",
                            doc_exc,
                        )
                        return None

            logger.warning(
                "Не удалось загрузить фото в VK для peer_id={}: {}",
                chat_id,
                exc,
            )
            return None
        except Exception as exc:
            logger.warning(
                "Не удалось загрузить фото в VK для peer_id={}: {}",
                chat_id,
                exc,
            )
            return None

    async def _upload_video_as_doc(
        self,
        chat_id: int,
        video: VideoAttachment,
    ) -> str | None:
        if video.data is None or video.too_large:
            return None

        try:
            return await self._call_with_retry(
                self._doc_uploader.upload,
                video.data,
                peer_id=chat_id,
                title=video.filename,
            )
        except VKAPIError as exc:
            if exc.code == 15:
                logger.error(
                    "Нет прав у VK_TOKEN для загрузки документов (peer_id={}): добавьте право "
                    "«Документы сообщества» (docs) в ключе доступа сообщества. ({})",
                    chat_id,
                    exc,
                )
            else:
                logger.warning(
                    "Не удалось загрузить видео '{}' как документ в VK для peer_id={}: {}",
                    video.title,
                    chat_id,
                    exc,
                )
            return None
        except Exception as exc:
            logger.warning(
                "Не удалось загрузить видео '{}' как документ в VK для peer_id={}: {}",
                video.title,
                chat_id,
                exc,
            )
            return None

    async def _call_with_retry(
        self,
        func: Callable[..., Awaitable[T]],
        *args: Any,
        **kwargs: Any,
    ) -> T:
        """Выполняет запрос к VK API с повторами при rate-limit (код 6) и сетевых ошибках."""
        for attempt in range(1, MAX_VK_RETRIES + 1):
            try:
                return await func(*args, **kwargs)
            except VKAPIError as exc:
                if (
                    exc.code not in RETRYABLE_VK_ERROR_CODES
                    or attempt == MAX_VK_RETRIES
                ):
                    raise
                delay = 1.5 * attempt
                logger.warning(
                    "Ошибка VK API code={} ({}): повтор через {} с (попытка {}/{})",
                    exc.code,
                    exc,
                    delay,
                    attempt,
                    MAX_VK_RETRIES,
                )
                await asyncio.sleep(delay)
            except (aiohttp.ClientError, TimeoutError) as exc:
                if attempt == MAX_VK_RETRIES:
                    raise
                delay = 2 * attempt
                logger.warning(
                    "Сетевая ошибка VK ({}): повтор через {} с (попытка {}/{})",
                    exc,
                    delay,
                    attempt,
                    MAX_VK_RETRIES,
                )
                await asyncio.sleep(delay)
        raise RuntimeError("Недостижимое состояние в _call_with_retry")

    def _log_sent(self, chat_id: int, message: UnifiedMessage) -> None:
        logger.info(
            "Сообщение от '{}' отправлено в VK peer_id={} (фото={}, видео={}, посты={}, пересланные={})",
            message.sender_name,
            chat_id,
            len(message.photos),
            len(message.videos),
            len(message.posts),
            len(message.forwarded_messages),
        )

    async def close(self) -> None:
        if self._owns_api:
            try:
                await self._api.http_client.close()
            except Exception:
                logger.debug("Сессия VK HTTP-клиента уже закрыта")
