from __future__ import annotations

import html

from src.core.models import (
    ForwardedMessage,
    ReplyContext,
    UnifiedMessage,
    VideoAttachment,
    WallPost,
)
from src.core.text_utils import split_text as _split_text

TELEGRAM_MAX_TEXT_LENGTH = 4096
TELEGRAM_MAX_CAPTION_LENGTH = 1024
TELEGRAM_MAX_MEDIA_GROUP_SIZE = 10


def format_reply_context(reply: ReplyContext) -> str:
    """Форматирует цитату ответа в HTML blockquote для Telegram."""
    safe_sender = html.escape(reply.sender_name)
    safe_text = html.escape(reply.text.strip()) if reply.text.strip() else ""
    if safe_text:
        return f"<blockquote>↩️ <b>{safe_sender}:</b> {safe_text}</blockquote>"
    return f"<blockquote>↩️ <b>В ответ {safe_sender}</b></blockquote>"


def format_forwarded_origin(
    forwarded_from: str,
    forwarded_url: str | None = None,
) -> str:
    """Форматирует пометку об источнике пересланного сообщения."""
    safe_from = html.escape(forwarded_from)
    if forwarded_url:
        safe_url = html.escape(forwarded_url, quote=True)
        return f'↪️ <i>Переслано от <a href="{safe_url}">{safe_from}</a></i>'
    return f"↪️ <i>Переслано от {safe_from}</i>"


def format_text_message(message: UnifiedMessage) -> str:
    """Форматирует сообщение в HTML для Telegram с экранированием спецсимволов."""
    parts: list[str] = [f"<b>{html.escape(message.sender_name)}</b>"]

    if message.reply_to is not None:
        parts.append(format_reply_context(message.reply_to))

    if message.forwarded_from:
        parts.append(
            format_forwarded_origin(message.forwarded_from, message.forwarded_url)
        )

    body = html.escape(message.text.strip()) if message.text.strip() else ""
    if body:
        parts.append(body)

    return "\n".join(parts)


def format_forwarded_message(
    fwd: ForwardedMessage,
    outer_sender_name: str | None = None,
    reply_to: ReplyContext | None = None,
    depth: int = 0,
) -> str:
    """Форматирует пересланное сообщение (например, из fwd_messages VK) в HTML."""
    parts: list[str] = []
    if outer_sender_name:
        parts.append(f"<b>{html.escape(outer_sender_name)}</b>")
    if reply_to is not None:
        parts.append(format_reply_context(reply_to))

    prefix = "  " * depth
    parts.append(f"{prefix}↪️ <b>{html.escape(fwd.sender_name)}</b>")

    if fwd.text.strip():
        parts.append(html.escape(fwd.text.strip()))

    return "\n".join(parts)


def format_video_fallback(
    sender_name: str,
    video: VideoAttachment,
    include_header: bool = True,
) -> str:
    """Форматирует фоллбэк-сообщение для видео со ссылкой на VK или пометкой о размере."""
    safe_title = html.escape(video.title)
    if video.url:
        safe_url = html.escape(video.url, quote=True)
        link_line = f'🎬 <a href="{safe_url}">{safe_title}</a>'
    elif video.too_large:
        link_line = f"🎬 Видео «{safe_title}» превышает лимит 20 МБ"
    else:
        link_line = f"🎬 {safe_title}"

    if include_header:
        return f"<b>{html.escape(sender_name)}</b>\n{link_line}"
    return link_line


def format_wall_post(
    post: WallPost,
    sender_name: str | None = None,
) -> str:
    """Форматирует пост со стены VK в HTML для Telegram."""
    safe_author = html.escape(post.author)
    safe_url = html.escape(post.url, quote=True)
    parts: list[str] = []

    if sender_name:
        parts.append(f"<b>{html.escape(sender_name)}</b>")

    parts.append(f'📌 <b><a href="{safe_url}">{safe_author}</a></b>')

    if post.text.strip():
        parts.append(html.escape(post.text.strip()))

    return "\n".join(parts)


def split_text(text: str, max_length: int = TELEGRAM_MAX_TEXT_LENGTH) -> list[str]:
    """Разбивает длинный текст на части не длиннее max_length символов."""
    return _split_text(text, max_length=max_length)
