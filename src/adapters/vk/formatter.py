from __future__ import annotations

from src.core.models import (
    ForwardedMessage,
    ReplyContext,
    UnifiedMessage,
    VideoAttachment,
    WallPost,
)
from src.core.text_utils import split_text as _split_text

VK_MAX_TEXT_LENGTH = 4096
VK_MAX_ATTACHMENTS = 10


def format_vk_reply(reply: ReplyContext) -> str:
    """Форматирует цитату ответа в чистом тексте для VK."""
    if reply.text.strip():
        return f"↩️ В ответ {reply.sender_name}: «{reply.text.strip()}»"
    return f"↩️ В ответ {reply.sender_name}"


def format_vk_forwarded_origin(
    forwarded_from: str,
    forwarded_url: str | None = None,
) -> str:
    """Форматирует пометку об источнике пересланного сообщения для VK."""
    if forwarded_url:
        return f"↪️ Переслано от {forwarded_from} ({forwarded_url})"
    return f"↪️ Переслано от {forwarded_from}"


def format_vk_text_message(message: UnifiedMessage) -> str:
    """Форматирует основное сообщение в чистом тексте для VK."""
    parts: list[str] = [f"{message.sender_name}:"]

    if message.reply_to is not None:
        parts.append(format_vk_reply(message.reply_to))

    if message.forwarded_from:
        parts.append(
            format_vk_forwarded_origin(message.forwarded_from, message.forwarded_url)
        )

    if message.text.strip():
        parts.append(message.text.strip())

    return "\n".join(parts)


def format_vk_video_fallback(video: VideoAttachment) -> str:
    """Форматирует текстовый фоллбэк для видео, которое не удалось прикрепить файлом."""
    if video.url:
        return f"🎬 {video.title}\n{video.url}"
    if video.too_large:
        return (
            f"🎬 Видео из Telegram («{video.title}») превышает лимит 20 МБ "
            "и не может быть переслано"
        )
    return f"🎬 Видео «{video.title}» (не удалось загрузить)"


def format_vk_wall_post(
    post: WallPost,
    sender_name: str | None = None,
) -> str:
    """Форматирует пост со стены в чистом тексте для VK."""
    parts: list[str] = []
    if sender_name:
        parts.append(f"{sender_name}:")
    parts.append(f"📌 {post.author}")
    if post.url:
        parts.append(post.url)
    if post.text.strip():
        parts.append(post.text.strip())
    return "\n".join(parts)


def format_vk_forwarded_message(
    fwd: ForwardedMessage,
    outer_sender_name: str | None = None,
    reply_to: ReplyContext | None = None,
    depth: int = 0,
) -> str:
    """Форматирует пересланное сообщение в чистом тексте для VK."""
    parts: list[str] = []
    if outer_sender_name:
        parts.append(f"{outer_sender_name}:")
    if reply_to is not None:
        parts.append(format_vk_reply(reply_to))

    prefix = "  " * depth
    parts.append(f"{prefix}↪️ {fwd.sender_name}:")
    if fwd.text.strip():
        parts.append(fwd.text.strip())
    return "\n".join(parts)


def split_vk_text(text: str, max_length: int = VK_MAX_TEXT_LENGTH) -> list[str]:
    """Разбивает длинный текст под лимит сообщения VK."""
    return _split_text(text, max_length=max_length)
