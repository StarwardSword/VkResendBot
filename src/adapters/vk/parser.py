from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from src.core.models import (
    ForwardedMessage,
    PhotoAttachment,
    ReplyContext,
    UnifiedMessage,
    VideoAttachment,
    WallPost,
)
from src.core.text_utils import truncate_snippet

MAX_FWD_DEPTH = 5


def _att_type(attachment: Any) -> str:
    raw_type = getattr(attachment, "type", "")
    if hasattr(raw_type, "value"):
        return str(raw_type.value).lower()
    return str(raw_type).lower()


def _fallback_author_name(author_id: int) -> str:
    return f"Сообщество {abs(author_id)}" if author_id < 0 else f"Пользователь {author_id}"


def extract_best_photo_url(photo: Any) -> str | None:
    """Выбирает URL фотографии в максимальном доступном разрешении."""
    if photo is None:
        return None

    best_url: str | None = None
    best_area = -1

    orig = getattr(photo, "orig_photo", None)
    if orig is not None and getattr(orig, "url", None):
        best_url = str(orig.url)
        best_area = int(getattr(orig, "width", 0) or 0) * int(
            getattr(orig, "height", 0) or 0
        )

    sizes = getattr(photo, "sizes", None) or []
    for size in sizes:
        url = getattr(size, "url", None)
        if not url:
            continue
        width = int(getattr(size, "width", 0) or 0)
        height = int(getattr(size, "height", 0) or 0)
        area = width * height
        if best_url is None or area >= best_area:
            best_url = str(url)
            best_area = area

    return best_url


def _extract_best_image_url(images: Sequence[Any] | None) -> str | None:
    """Выбирает URL превью видео максимального размера."""
    if not images:
        return None

    best_url: str | None = None
    best_area = -1
    for img in images:
        url = getattr(img, "url", None)
        if not url:
            continue
        area = int(getattr(img, "width", 0) or 0) * int(getattr(img, "height", 0) or 0)
        if best_url is None or area >= best_area:
            best_url = str(url)
            best_area = area

    return best_url


def _extract_direct_mp4_url(video: Any) -> str | None:
    """Извлекает прямую ссылку на MP4 из video.files, если VK её отдал."""
    files = getattr(video, "files", None)
    if not files:
        return None

    for key in ("mp4_720", "mp4_480", "mp4_360", "mp4_240", "mp4_1080"):
        val = (
            files.get(key)
            if isinstance(files, dict)
            else getattr(files, key, None)
        )
        if val:
            return str(val)
    return None


def extract_video_attachment(video: Any) -> VideoAttachment | None:
    """Извлекает метаданные видео (название, прямую ссылку, превью и URL для скачивания)."""
    if video is None:
        return None

    owner_id = getattr(video, "owner_id", None)
    video_id = getattr(video, "id", None)
    if owner_id is None or video_id is None:
        return None

    base_url = f"https://vk.com/video{owner_id}_{video_id}"
    access_key = getattr(video, "access_key", None)
    player_url = getattr(video, "player", None)
    direct_url = _extract_direct_mp4_url(video)

    download_urls: list[str] = []
    if player_url:
        download_urls.append(str(player_url))
    if access_key:
        download_urls.append(f"{base_url}?list={access_key}")
    download_urls.append(base_url)

    title = (getattr(video, "title", None) or "").strip() or "Видео ВКонтакте"
    preview_url = _extract_best_image_url(
        getattr(video, "image", None)
    ) or _extract_best_image_url(getattr(video, "first_frame", None))

    return VideoAttachment(
        title=title,
        url=base_url,
        preview_url=preview_url,
        direct_url=direct_url,
        download_urls=download_urls,
    )


def parse_media_attachments(
    attachments: Sequence[Any] | None,
) -> tuple[list[PhotoAttachment], list[VideoAttachment]]:
    """Извлекает только фотографии и видео, игнорируя стикеры, голосовые и прочее."""
    photos: list[PhotoAttachment] = []
    videos: list[VideoAttachment] = []

    if not attachments:
        return photos, videos

    for att in attachments:
        kind = _att_type(att)
        if kind == "photo":
            url = extract_best_photo_url(getattr(att, "photo", None))
            if url:
                photos.append(PhotoAttachment(url=url))
        elif kind == "video":
            video = extract_video_attachment(getattr(att, "video", None))
            if video:
                videos.append(video)

    return photos, videos


def _wall_author_id(wall: Any) -> int | None:
    owner_id = getattr(wall, "owner_id", None)
    if owner_id is not None:
        return int(owner_id)
    from_id = getattr(wall, "from_id", None)
    if from_id is not None:
        return int(from_id)
    return None


def collect_wall_owner_ids(attachments: Sequence[Any] | None) -> set[int]:
    """Собирает все ID авторов/сообществ из вложенных постов и их репостов (copy_history)."""
    ids: set[int] = set()
    if not attachments:
        return ids

    for att in attachments:
        if _att_type(att) != "wall":
            continue
        wall = getattr(att, "wall", None)
        if wall is None:
            continue
        author_id = _wall_author_id(wall)
        if author_id is not None:
            ids.add(author_id)
        for repost in getattr(wall, "copy_history", None) or []:
            repost_author_id = _wall_author_id(repost)
            if repost_author_id is not None:
                ids.add(repost_author_id)

    return ids


def collect_message_author_ids(
    message: Any,
    max_depth: int = MAX_FWD_DEPTH,
) -> set[int]:
    """Собирает все ID пользователей/сообществ из постов, ответа и пересланных сообщений."""
    ids: set[int] = set()
    ids.update(collect_wall_owner_ids(getattr(message, "attachments", None)))

    reply = getattr(message, "reply_message", None)
    if reply is not None:
        reply_from_id = getattr(reply, "from_id", None)
        if reply_from_id is not None:
            ids.add(int(reply_from_id))

    def _collect_fwd(fwd_list: Sequence[Any] | None, depth: int) -> None:
        if not fwd_list or depth > max_depth:
            return
        for fwd in fwd_list:
            from_id = getattr(fwd, "from_id", None)
            if from_id is not None:
                ids.add(int(from_id))
            ids.update(collect_wall_owner_ids(getattr(fwd, "attachments", None)))
            _collect_fwd(getattr(fwd, "fwd_messages", None), depth + 1)

    _collect_fwd(getattr(message, "fwd_messages", None), depth=1)
    return ids


def _extract_single_wall_post(
    wall: Any, author_names: dict[int, str]
) -> WallPost | None:
    owner_id = _wall_author_id(wall)
    post_id = getattr(wall, "id", None)
    if owner_id is None or post_id is None:
        return None

    author = author_names.get(owner_id) or _fallback_author_name(owner_id)
    text = (getattr(wall, "text", None) or "").strip()
    photos, videos = parse_media_attachments(getattr(wall, "attachments", None))
    url = f"https://vk.com/wall{owner_id}_{post_id}"

    return WallPost(
        author=author,
        text=text,
        url=url,
        photos=photos,
        videos=videos,
    )


def parse_wall_posts(
    attachments: Sequence[Any] | None,
    author_names: dict[int, str] | None = None,
) -> list[WallPost]:
    """Извлекает посты со стены (включая вложенные репосты copy_history)."""
    posts: list[WallPost] = []
    if not attachments:
        return posts

    resolved = author_names or {}
    for att in attachments:
        if _att_type(att) != "wall":
            continue
        wall = getattr(att, "wall", None)
        if wall is None:
            continue

        main_post = _extract_single_wall_post(wall, resolved)
        if main_post is not None:
            posts.append(main_post)

        for repost in getattr(wall, "copy_history", None) or []:
            repost_obj = _extract_single_wall_post(repost, resolved)
            if repost_obj is not None:
                posts.append(repost_obj)

    return posts


def parse_reply_message(
    reply: Any,
    author_names: dict[int, str] | None = None,
) -> ReplyContext | None:
    """Извлекает контекст сообщения, на которое дан ответ в VK."""
    if reply is None:
        return None

    resolved = author_names or {}
    from_id = getattr(reply, "from_id", None)
    if from_id is not None:
        sender_name = resolved.get(int(from_id)) or _fallback_author_name(int(from_id))
    else:
        sender_name = "Неизвестный отправитель"

    raw_text = (getattr(reply, "text", None) or "").strip()
    if raw_text:
        snippet = truncate_snippet(raw_text)
    else:
        atts = getattr(reply, "attachments", None) or []
        kinds = {_att_type(att) for att in atts}
        if "photo" in kinds:
            snippet = "[фото]"
        elif "video" in kinds:
            snippet = "[видео]"
        elif "wall" in kinds:
            snippet = "[пост]"
        elif atts:
            snippet = "[вложение]"
        else:
            snippet = ""

    return ReplyContext(sender_name=sender_name, text=snippet)


def parse_forwarded_messages(
    fwd_messages: Sequence[Any] | None,
    author_names: dict[int, str] | None = None,
    max_depth: int = MAX_FWD_DEPTH,
    _depth: int = 1,
) -> list[ForwardedMessage]:
    """Рекурсивно разбирает пересланные сообщения VK (fwd_messages)."""
    if not fwd_messages or _depth > max_depth:
        return []

    resolved = author_names or {}
    result: list[ForwardedMessage] = []

    for fwd in fwd_messages:
        from_id = getattr(fwd, "from_id", None)
        if from_id is not None:
            sender_name = resolved.get(int(from_id)) or _fallback_author_name(
                int(from_id)
            )
        else:
            sender_name = "Неизвестный отправитель"

        text = (getattr(fwd, "text", None) or "").strip()
        attachments = getattr(fwd, "attachments", None)
        photos, videos = parse_media_attachments(attachments)
        posts = parse_wall_posts(attachments, author_names=resolved)
        nested = parse_forwarded_messages(
            getattr(fwd, "fwd_messages", None),
            author_names=resolved,
            max_depth=max_depth,
            _depth=_depth + 1,
        )

        item = ForwardedMessage(
            sender_name=sender_name,
            text=text,
            photos=photos,
            videos=videos,
            posts=posts,
            forwarded_messages=nested,
        )
        if item.has_content:
            result.append(item)

    return result


def parse_vk_message(
    message: Any,
    sender_name: str,
    wall_author_names: dict[int, str] | None = None,
    author_names: dict[int, str] | None = None,
) -> UnifiedMessage:
    """Преобразует сообщение VK в UnifiedMessage (включая reply_message и fwd_messages)."""
    resolved: dict[int, str] = {}
    if wall_author_names:
        resolved.update(wall_author_names)
    if author_names:
        resolved.update(author_names)

    text = (getattr(message, "text", None) or "").strip()
    attachments = getattr(message, "attachments", None)
    photos, videos = parse_media_attachments(attachments)
    posts = parse_wall_posts(attachments, author_names=resolved)
    reply_to = parse_reply_message(
        getattr(message, "reply_message", None), author_names=resolved
    )
    forwarded_messages = parse_forwarded_messages(
        getattr(message, "fwd_messages", None), author_names=resolved
    )

    return UnifiedMessage(
        sender_name=sender_name,
        text=text,
        photos=photos,
        videos=videos,
        posts=posts,
        reply_to=reply_to,
        forwarded_messages=forwarded_messages,
    )
