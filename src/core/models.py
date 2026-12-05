from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, model_validator

PlatformType = Literal["vk", "telegram"]


class Endpoint(BaseModel, frozen=True):
    """Точка маршрутизации: платформа и идентификатор чата."""

    type: PlatformType
    chat_id: int


class PhotoAttachment(BaseModel):
    """Изображение, готовое к отправке в целевую соцсеть (по URL или байтами)."""

    url: str | None = None
    data: bytes | None = Field(default=None, repr=False)
    filename: str = "photo.jpg"

    @model_validator(mode="after")
    def _validate_source(self) -> PhotoAttachment:
        if not self.url and self.data is None:
            raise ValueError("PhotoAttachment должен содержать url или data")
        return self


class VideoAttachment(BaseModel):
    """Видеовложение с метаданными, опциональным превью и/или бинарными данными."""

    title: str
    url: str = ""
    preview_url: str | None = None
    preview_data: bytes | None = Field(default=None, repr=False)
    direct_url: str | None = None
    download_urls: list[str] = Field(default_factory=list)
    data: bytes | None = Field(default=None, repr=False)
    filename: str = "video.mp4"
    too_large: bool = False


class WallPost(BaseModel):
    """Пост со стены (включая вложенные медиа)."""

    author: str
    text: str = ""
    url: str
    photos: list[PhotoAttachment] = Field(default_factory=list)
    videos: list[VideoAttachment] = Field(default_factory=list)


class ReplyContext(BaseModel):
    """Контекст сообщения, на которое дан ответ."""

    sender_name: str
    text: str = ""


class ForwardedMessage(BaseModel):
    """Пересланное сообщение (например, из fwd_messages ВКонтакте)."""

    sender_name: str
    text: str = ""
    photos: list[PhotoAttachment] = Field(default_factory=list)
    videos: list[VideoAttachment] = Field(default_factory=list)
    posts: list[WallPost] = Field(default_factory=list)
    forwarded_messages: list[ForwardedMessage] = Field(default_factory=list)

    @property
    def has_content(self) -> bool:
        return bool(
            self.text.strip()
            or self.photos
            or self.videos
            or self.posts
            or any(fwd.has_content for fwd in self.forwarded_messages)
        )


class UnifiedMessage(BaseModel):
    """Унифицированная модель сообщения между адаптерами соцсетей."""

    sender_name: str
    text: str = ""
    photos: list[PhotoAttachment] = Field(default_factory=list)
    videos: list[VideoAttachment] = Field(default_factory=list)
    posts: list[WallPost] = Field(default_factory=list)
    reply_to: ReplyContext | None = None
    forwarded_from: str | None = None
    forwarded_url: str | None = None
    forwarded_messages: list[ForwardedMessage] = Field(default_factory=list)

    @property
    def has_content(self) -> bool:
        """Возвращает True, если в сообщении есть хоть какой-то поддерживаемый контент."""
        return bool(
            self.text.strip()
            or self.photos
            or self.videos
            or self.posts
            or any(fwd.has_content for fwd in self.forwarded_messages)
        )
