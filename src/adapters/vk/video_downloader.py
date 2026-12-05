from __future__ import annotations

import asyncio
import copy
import shutil
import tempfile
from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import aiohttp
import yt_dlp
from loguru import logger

# Лимит Telegram Bot API на загрузку файлов — 50 МБ
TELEGRAM_MAX_VIDEO_BYTES = 50 * 1024 * 1024
DEFAULT_VIDEO_TIMEOUT_SECONDS = 120


class _YtDlpLogger:
    """Перенаправляет вывод yt-dlp в loguru, убирая сырой спам в stderr."""

    def debug(self, msg: str) -> None:
        if msg:
            logger.debug("[yt-dlp] {}", msg)

    def warning(self, msg: str) -> None:
        if msg:
            logger.debug("[yt-dlp] {}", msg)

    def error(self, msg: str) -> None:
        if msg:
            logger.debug("[yt-dlp] {}", msg)


async def _download_direct_mp4(
    url: str,
    output_dir: Path,
    max_size_bytes: int,
    timeout_seconds: int,
) -> Path | None:
    """Скачивает прямой MP4-файл с контролем лимита размера по ходу загрузки."""
    output_dir.mkdir(parents=True, exist_ok=True)
    dest = output_dir / "video.mp4"
    timeout = aiohttp.ClientTimeout(total=timeout_seconds)
    downloaded = 0

    try:
        async with aiohttp.ClientSession(timeout=timeout) as session:
            async with session.get(url) as resp:
                if resp.status != 200:
                    return None
                if resp.content_length and resp.content_length > max_size_bytes:
                    logger.warning(
                        "Прямое видео {} превышает лимит ({} байт)",
                        url,
                        resp.content_length,
                    )
                    return None
                with dest.open("wb") as f:
                    async for chunk in resp.content.iter_chunked(64 * 1024):
                        downloaded += len(chunk)
                        if downloaded > max_size_bytes:
                            return None
                        f.write(chunk)
    except Exception as exc:
        logger.warning("Не удалось скачать прямое видео {}: {}", url, exc)
        return None

    return dest if downloaded > 0 else None


def _mirror_vk_ru_cookies(cookiejar: Any) -> None:
    """Дублирует cookies доменов vk.ru / vkvideo.ru на .vk.com, т.к. yt-dlp шлёт запросы на vk.com."""
    existing_vk_com = {
        c.name for c in cookiejar if c.domain.lstrip(".").endswith("vk.com")
    }
    to_add = []
    for cookie in list(cookiejar):
        domain = cookie.domain.lstrip(".")
        if domain in ("vk.ru", "vkvideo.ru") or domain.endswith(
            (".vk.ru", ".vkvideo.ru")
        ):
            if cookie.name not in existing_vk_com:
                cloned = copy.copy(cookie)
                cloned.domain = ".vk.com"
                cloned.domain_initial_dot = True
                cloned.domain_specified = True
                to_add.append(cloned)
                existing_vk_com.add(cookie.name)
    for c in to_add:
        cookiejar.set_cookie(c)


def _download_ytdlp_sync(
    url: str,
    output_dir: Path,
    max_size_bytes: int,
    cookies_file: str | None = None,
    cookies_from_browser: str | None = None,
) -> Path | None:
    """Синхронно скачивает видео через yt-dlp в output_dir с ограничением размера."""
    output_dir.mkdir(parents=True, exist_ok=True)
    ydl_opts: dict[str, Any] = {
        "outtmpl": str(output_dir / "video.%(ext)s"),
        "format": (
            f"best[ext=mp4][protocol=https][filesize<={max_size_bytes}]/"
            f"best[ext=mp4][filesize<={max_size_bytes}]/"
            f"best[filesize<={max_size_bytes}]/"
            "best[ext=mp4][protocol=https]/"
            "best[ext=mp4]/best"
        ),
        "max_filesize": max_size_bytes,
        "noplaylist": True,
        "quiet": True,
        "no_warnings": True,
        "logger": _YtDlpLogger(),
        "retries": 3,
        "fragment_retries": 3,
        "socket_timeout": 30,
    }
    if cookies_file:
        ydl_opts["cookiefile"] = cookies_file
    elif cookies_from_browser:
        ydl_opts["cookiesfrombrowser"] = (cookies_from_browser,)

    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        try:
            _mirror_vk_ru_cookies(ydl.cookiejar)
            info = ydl.extract_info(url, download=True)
        except Exception as exc:
            err_text = str(exc).lower()
            is_browser_cookie_err = any(
                marker in err_text
                for marker in ("could not find", "cookie", "browser", "keyring", "dpapi")
            )
            if not cookies_from_browser or cookies_file or not is_browser_cookie_err:
                raise
            logger.warning(
                "Не удалось прочитать cookies из браузера '{}': {}. Пробую без cookies.",
                cookies_from_browser,
                exc,
            )
            ydl_opts.pop("cookiesfrombrowser", None)
            with yt_dlp.YoutubeDL(ydl_opts) as fallback_ydl:
                info = fallback_ydl.extract_info(url, download=True)
        if not info:
            return None

    files = [
        p
        for p in output_dir.iterdir()
        if p.is_file() and not p.name.endswith(".part")
    ]
    if not files:
        return None

    video_path = max(files, key=lambda p: p.stat().st_size)
    size = video_path.stat().st_size
    if size == 0 or size > max_size_bytes:
        logger.warning(
            "Видео {} не подходит по размеру ({} байт, лимит {} байт)",
            url,
            size,
            max_size_bytes,
        )
        return None

    return video_path


@asynccontextmanager
async def downloaded_video(
    urls: str | Sequence[str],
    direct_url: str | None = None,
    max_size_bytes: int = TELEGRAM_MAX_VIDEO_BYTES,
    timeout_seconds: int = DEFAULT_VIDEO_TIMEOUT_SECONDS,
    cookies_file: str | None = None,
    cookies_from_browser: str | None = None,
) -> AsyncIterator[Path | None]:
    """
    Асинхронный контекстный менеджер для скачивания видео.
    Сначала пробует direct_url (если VK отдал прямой MP4), затем список URL через yt-dlp.
    При ошибке или превышении лимита 50 МБ возвращает None.
    Временная директория гарантированно удаляется при выходе из контекста.
    """
    candidate_urls = [urls] if isinstance(urls, str) else list(urls)
    tmp_dir = Path(tempfile.mkdtemp(prefix="vk_video_"))
    video_path: Path | None = None

    try:
        if direct_url:
            video_path = await _download_direct_mp4(
                direct_url, tmp_dir / "direct", max_size_bytes, timeout_seconds
            )

        if video_path is None:
            for idx, url in enumerate(candidate_urls):
                attempt_dir = tmp_dir / f"attempt_{idx}"
                try:
                    video_path = await asyncio.wait_for(
                        asyncio.to_thread(
                            _download_ytdlp_sync,
                            url,
                            attempt_dir,
                            max_size_bytes,
                            cookies_file,
                            cookies_from_browser,
                        ),
                        timeout=timeout_seconds,
                    )
                    if video_path is not None:
                        break
                except TimeoutError:
                    logger.warning(
                        "Таймаут скачивания видео {} ({} с)", url, timeout_seconds
                    )
                except Exception as exc:
                    logger.warning("Не удалось скачать видео {} через yt-dlp: {}", url, exc)
    finally:
        pass

    try:
        yield video_path
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)
