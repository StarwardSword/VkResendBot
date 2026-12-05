from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from vkbottle import VKAPIError

from src.adapters.vk import target as vk_target_module
from src.adapters.vk.target import VKTarget
from src.core.models import PhotoAttachment, UnifiedMessage, VideoAttachment

PEER_ID = 2000000001


def _make_vk_target() -> tuple[VKTarget, AsyncMock, AsyncMock, AsyncMock]:
    send_mock = AsyncMock()
    api = SimpleNamespace(messages=SimpleNamespace(send=send_mock))
    vk_target = VKTarget(api=api)  # type: ignore[arg-type]

    photo_upload = AsyncMock(side_effect=lambda data, peer_id=None: f"photo-1_{len(data)}")
    doc_upload = AsyncMock(side_effect=lambda data, peer_id=None, title="": f"doc-1_{len(data)}")
    vk_target._photo_uploader = SimpleNamespace(upload=photo_upload)  # type: ignore[assignment]
    vk_target._doc_uploader = SimpleNamespace(upload=doc_upload)  # type: ignore[assignment]

    return vk_target, send_mock, photo_upload, doc_upload


async def test_vk_target_sends_text_and_photos() -> None:
    vk, send_mock, photo_upload, _ = _make_vk_target()
    msg = UnifiedMessage(
        sender_name="Олег",
        text="Фоточки",
        photos=[
            PhotoAttachment(data=b"123"),
            PhotoAttachment(data=b"12345"),
        ],
    )

    await vk.send(PEER_ID, msg)

    assert photo_upload.await_count == 2
    send_mock.assert_awaited_once_with(
        peer_id=PEER_ID,
        random_id=0,
        message="Олег:\nФоточки",
        attachment="photo-1_3,photo-1_5",
    )


async def test_vk_target_uploads_video_as_doc() -> None:
    vk, send_mock, _, doc_upload = _make_vk_target()
    msg = UnifiedMessage(
        sender_name="Анна",
        text="Видео",
        videos=[VideoAttachment(title="clip.mp4", filename="clip.mp4", data=b"mp4data")],
    )

    await vk.send(PEER_ID, msg)

    doc_upload.assert_awaited_once_with(b"mp4data", peer_id=PEER_ID, title="clip.mp4")
    send_mock.assert_awaited_once_with(
        peer_id=PEER_ID,
        random_id=0,
        message="Анна:\nВидео",
        attachment="doc-1_7",
    )


async def test_vk_target_video_too_large_uses_preview_and_fallback() -> None:
    vk, send_mock, photo_upload, doc_upload = _make_vk_target()
    msg = UnifiedMessage(
        sender_name="Анна",
        text="",
        videos=[
            VideoAttachment(
                title="huge.mp4",
                preview_data=b"thumb",
                too_large=True,
            )
        ],
    )

    await vk.send(PEER_ID, msg)

    doc_upload.assert_not_awaited()
    photo_upload.assert_awaited_once()
    send_mock.assert_awaited_once()
    kwargs = send_mock.call_args.kwargs
    assert "huge.mp4" in kwargs["message"]
    assert "20 МБ" in kwargs["message"]
    assert kwargs["attachment"] == "photo-1_5"


async def test_vk_target_batches_more_than_10_attachments() -> None:
    vk, send_mock, _, _ = _make_vk_target()
    msg = UnifiedMessage(
        sender_name="Иван",
        text="Много фото",
        photos=[PhotoAttachment(data=bytes([i])) for i in range(12)],
    )

    await vk.send(PEER_ID, msg)

    assert send_mock.await_count == 2
    first_atts = send_mock.call_args_list[0].kwargs["attachment"].split(",")
    second_atts = send_mock.call_args_list[1].kwargs["attachment"].split(",")
    assert len(first_atts) == 10
    assert len(second_atts) == 2


async def test_vk_target_retries_on_rate_limit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    vk, send_mock, _, _ = _make_vk_target()
    sleep_mock = AsyncMock()
    monkeypatch.setattr(vk_target_module.asyncio, "sleep", sleep_mock)

    rate_err = VKAPIError[6](error_msg="Too many requests per second")
    send_mock.side_effect = [rate_err, None]

    await vk.send(PEER_ID, UnifiedMessage(sender_name="Иван", text="Тест"))

    assert send_mock.await_count == 2
    assert sleep_mock.await_count == 1


async def test_vk_target_photo_retries_with_peer_id_zero_and_falls_back_to_doc() -> None:
    vk, send_mock, photo_upload, doc_upload = _make_vk_target()
    photo_err = VKAPIError[100](error_msg="photo is undefined")
    photo_upload.side_effect = [photo_err, photo_err]

    msg = UnifiedMessage(
        sender_name="Иван",
        text="Картинка",
        photos=[PhotoAttachment(data=b"imgdata", filename="pic.jpg")],
    )

    await vk.send(PEER_ID, msg)

    assert photo_upload.await_count == 2
    assert photo_upload.call_args_list[0].kwargs["peer_id"] == PEER_ID
    assert photo_upload.call_args_list[1].kwargs["peer_id"] == 0
    doc_upload.assert_awaited_once_with(b"imgdata", peer_id=PEER_ID, title="pic.jpg")
    send_mock.assert_awaited_once_with(
        peer_id=PEER_ID,
        random_id=0,
        message="Иван:\nКартинка",
        attachment="doc-1_7",
    )
