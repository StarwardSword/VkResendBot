from __future__ import annotations

import io
from collections.abc import Sequence
from typing import Any

from loguru import logger

from src.core.models import (
    PhotoAttachment,
    ReplyContext,
    UnifiedMessage,
    VideoAttachment,
)
from src.core.text_utils import truncate_snippet

# Лимит Telegram Bot API на скачивание файлов через getFile — 20 МБ
TELEGRAM_BOT_API_MAX_DOWNLOAD_BYTES = 20 * 1024 * 1024


def resolve_telegram_sender_name(message: Any) -> str:
    """Возвращает читаемое имя отправителя сообщения в Telegram."""
    from_user = getattr(message, "from_user", None)
    if from_user is not None:
        first_name = (getattr(from_user, "first_name", None) or "").strip()
        last_name = (getattr(from_user, "last_name", None) or "").strip()
        full_name = f"{first_name} {last_name}".strip()
        if full_name:
            return full_name
        username = (getattr(from_user, "username", None) or "").strip()
        if username:
            return f"@{username}"
        user_id = getattr(from_user, "id", None)
        if user_id is not None:
            return f"Пользователь {user_id}"

    sender_chat = getattr(message, "sender_chat", None)
    if sender_chat is not None:
        title = (getattr(sender_chat, "title", None) or "").strip()
        if title:
            return title
        chat_id = getattr(sender_chat, "id", None)
        if chat_id is not None:
            return f"Чат {chat_id}"

    return "Неизвестный отправитель"


def extract_forward_origin(message: Any) -> tuple[str | None, str | None]:
    """Извлекает источник пересланного сообщения Telegram и публичную ссылку (если есть)."""
    origin = getattr(message, "forward_origin", None)
    if origin is None:
        return None, None

    origin_type = str(getattr(origin, "type", "")).lower()

    if origin_type == "user":
        sender_user = getattr(origin, "sender_user", None)
        if sender_user is not None:
            first_name = (getattr(sender_user, "first_name", None) or "").strip()
            last_name = (getattr(sender_user, "last_name", None) or "").strip()
            full_name = f"{first_name} {last_name}".strip()
            if full_name:
                return full_name, None
            username = (getattr(sender_user, "username", None) or "").strip()
            if username:
                return f"@{username}", None
        return "Пользователь Telegram", None

    if origin_type == "hidden_user":
        name = (getattr(origin, "sender_user_name", None) or "").strip()
        return name or "Скрытый пользователь", None

    if origin_type == "chat":
        sender_chat = getattr(origin, "sender_chat", None)
        title = (getattr(sender_chat, "title", None) or "").strip() if sender_chat else ""
        signature = (getattr(origin, "author_signature", None) or "").strip()
        if title and signature:
            return f"Чат «{title}» ({signature})", None
        if title:
            return f"Чат «{title}»", None
        return "Чат Telegram", None

    if origin_type == "channel":
        chat = getattr(origin, "chat", None)
        title = (getattr(chat, "title", None) or "").strip() if chat else ""
        username = (getattr(chat, "username", None) or "").strip() if chat else ""
        msg_id = getattr(origin, "message_id", None)
        url = f"https://t.me/{username}/{msg_id}" if username and msg_id else None
        label = f"Канал «{title}»" if title else "Канал Telegram"
        return label, url

    return "Telegram", None


def extract_reply_context(message: Any) -> ReplyContext | None:
    """Извлекает контекст сообщения, на которое дан ответ в Telegram."""
    reply = getattr(message, "reply_to_message", None)
    if reply is None:
        return None

    sender_name = resolve_telegram_sender_name(reply)
    raw_text = (
        getattr(reply, "text", None) or getattr(reply, "caption", None) or ""
    ).strip()

    if raw_text:
        snippet = truncate_snippet(raw_text)
    elif getattr(reply, "photo", None):
        snippet = "[фото]"
    elif getattr(reply, "video", None):
        snippet = "[видео]"
    elif getattr(reply, "document", None):
        snippet = "[документ]"
    else:
        snippet = "[вложение]"

    return ReplyContext(sender_name=sender_name, text=snippet)


async def _download_telegram_file(bot: Any, file_id: str) -> bytes | None:
    """Скачивает файл из Telegram Bot API в память (bytes)."""
    buf = io.BytesIO()
    try:
        await bot.download(file_id, destination=buf)
        data = buf.getvalue()
        return data if data else None
    except Exception as exc:
        logger.warning("Не удалось скачать файл Telegram file_id={}: {}", file_id, exc)
        return None


async def parse_telegram_messages(
    messages: Sequence[Any],
    bot: Any,
) -> UnifiedMessage:
    """Преобразует одно или несколько сообщений Telegram (альбом) в UnifiedMessage."""
    if not messages:
        return UnifiedMessage(sender_name="Неизвестный отправитель")

    primary = messages[0]
    sender_name = resolve_telegram_sender_name(primary)
    reply_to = extract_reply_context(primary)
    forwarded_from, forwarded_url = extract_forward_origin(primary)

    text_parts: list[str] = []
    photos: list[PhotoAttachment] = []
    videos: list[VideoAttachment] = []

    for msg in messages:
        raw_text = (
            getattr(msg, "text", None) or getattr(msg, "caption", None) or ""
        ).strip()
        if raw_text:
            text_parts.append(raw_text)

        msg_photos = getattr(msg, "photo", None)
        if msg_photos:
            best_photo = msg_photos[-1]
            file_id = getattr(best_photo, "file_id", None)
            if file_id:
                data = await _download_telegram_file(bot, file_id)
                if data:
                    photos.append(
                        PhotoAttachment(
                            data=data,
                            filename=f"photo_{len(photos) + 1}.jpg",
                        )
                    )

        video = getattr(msg, "video", None)
        if video is not None:
            file_id = getattr(video, "file_id", None)
            file_name = (getattr(video, "file_name", None) or "").strip()
            title = file_name or "Видео из Telegram"
            filename = file_name if "." in file_name else f"video_{len(videos) + 1}.mp4"
            file_size = int(getattr(video, "file_size", None) or 0)

            thumbnail = getattr(video, "thumbnail", None)
            thumb_file_id = getattr(thumbnail, "file_id", None) if thumbnail else None

            if file_size > TELEGRAM_BOT_API_MAX_DOWNLOAD_BYTES:
                preview_data = (
                    await _download_telegram_file(bot, thumb_file_id)
                    if thumb_file_id
                    else None
                )
                videos.append(
                    VideoAttachment(
                        title=title,
                        filename=filename,
                        preview_data=preview_data,
                        too_large=True,
                    )
                )
            elif file_id:
                video_data = await _download_telegram_file(bot, file_id)
                if video_data is not None:
                    videos.append(
                        VideoAttachment(
                            title=title,
                            filename=filename,
                            data=video_data,
                        )
                    )
                else:
                    preview_data = (
                        await _download_telegram_file(bot, thumb_file_id)
                        if thumb_file_id
                        else None
                    )
                    videos.append(
                        VideoAttachment(
                            title=title,
                            filename=filename,
                            preview_data=preview_data,
                            too_large=True,
                        )
                    )

    return UnifiedMessage(
        sender_name=sender_name,
        text="\n".join(text_parts),
        photos=photos,
        videos=videos,
        reply_to=reply_to,
        forwarded_from=forwarded_from,
        forwarded_url=forwarded_url,
    )
