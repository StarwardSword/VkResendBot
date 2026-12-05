from __future__ import annotations

from types import SimpleNamespace

from src.adapters.vk.parser import (
    collect_message_author_ids,
    collect_wall_owner_ids,
    extract_best_photo_url,
    extract_video_attachment,
    parse_vk_message,
)


def test_extract_best_photo_url_picks_largest() -> None:
    photo = SimpleNamespace(
        sizes=[
            SimpleNamespace(width=100, height=100, url="https://img/small.jpg"),
            SimpleNamespace(width=1280, height=720, url="https://img/hd.jpg"),
            SimpleNamespace(width=640, height=480, url="https://img/mid.jpg"),
        ]
    )
    assert extract_best_photo_url(photo) == "https://img/hd.jpg"


def test_extract_video_attachment_with_access_key_and_preview() -> None:
    video = SimpleNamespace(
        owner_id=-12345,
        id=67890,
        access_key="abc123",
        title="Смешной кот",
        image=[
            SimpleNamespace(width=320, height=240, url="https://img/prev_small.jpg"),
            SimpleNamespace(width=800, height=600, url="https://img/prev_big.jpg"),
        ],
    )
    att = extract_video_attachment(video)
    assert att is not None
    assert att.title == "Смешной кот"
    assert att.url == "https://vk.com/video-12345_67890"
    assert "https://vk.com/video-12345_67890?list=abc123" in att.download_urls
    assert att.preview_url == "https://img/prev_big.jpg"


def test_parse_vk_message_parses_reply_and_fwd_and_ignores_stickers() -> None:
    msg = SimpleNamespace(
        text="  Привет!  ",
        reply_message=SimpleNamespace(from_id=101, text="Прошлое сообщение"),
        fwd_messages=[
            SimpleNamespace(
                from_id=202,
                text="Пересланное",
                attachments=[],
                fwd_messages=[],
            )
        ],
        attachments=[
            SimpleNamespace(type="sticker", sticker=SimpleNamespace(sticker_id=1)),
            SimpleNamespace(
                type="audio_message", audio_message=SimpleNamespace(link_ogg="x")
            ),
            SimpleNamespace(
                type="photo",
                photo=SimpleNamespace(
                    sizes=[
                        SimpleNamespace(
                            width=800, height=600, url="https://img/1.jpg"
                        )
                    ]
                ),
            ),
            SimpleNamespace(
                type="video",
                video=SimpleNamespace(
                    owner_id=10,
                    id=20,
                    title="Ролик",
                    image=[],
                ),
            ),
        ],
    )

    assert collect_message_author_ids(msg) == {101, 202}

    unified = parse_vk_message(
        msg,
        sender_name="Иван Иванов",
        author_names={101: "Мария", 202: "Пётр"},
    )

    assert unified.sender_name == "Иван Иванов"
    assert unified.text == "Привет!"
    assert [p.url for p in unified.photos] == ["https://img/1.jpg"]
    assert len(unified.videos) == 1
    assert unified.videos[0].url == "https://vk.com/video10_20"

    assert unified.reply_to is not None
    assert unified.reply_to.sender_name == "Мария"
    assert unified.reply_to.text == "Прошлое сообщение"

    assert len(unified.forwarded_messages) == 1
    assert unified.forwarded_messages[0].sender_name == "Пётр"
    assert unified.forwarded_messages[0].text == "Пересланное"


def test_parse_vk_message_only_sticker_has_no_content() -> None:
    msg = SimpleNamespace(
        text="",
        attachments=[
            SimpleNamespace(type="sticker", sticker=SimpleNamespace(sticker_id=42))
        ],
    )
    unified = parse_vk_message(msg, sender_name="Анна")
    assert unified.has_content is False


def test_parse_vk_message_nested_fwd_with_photo_has_content() -> None:
    inner_fwd = SimpleNamespace(
        from_id=303,
        text="Вложенный текст",
        attachments=[
            SimpleNamespace(
                type="photo",
                photo=SimpleNamespace(
                    sizes=[SimpleNamespace(width=500, height=500, url="https://img/fwd.jpg")]
                ),
            )
        ],
        fwd_messages=[],
    )
    outer_fwd = SimpleNamespace(
        from_id=202,
        text="",
        attachments=[],
        fwd_messages=[inner_fwd],
    )
    msg = SimpleNamespace(text="", attachments=[], fwd_messages=[outer_fwd])

    assert collect_message_author_ids(msg) == {202, 303}

    unified = parse_vk_message(
        msg,
        sender_name="Захар",
        author_names={202: "Олег", 303: "Елена"},
    )

    assert unified.has_content is True
    assert len(unified.forwarded_messages) == 1
    assert unified.forwarded_messages[0].sender_name == "Олег"
    assert len(unified.forwarded_messages[0].forwarded_messages) == 1
    nested = unified.forwarded_messages[0].forwarded_messages[0]
    assert nested.sender_name == "Елена"
    assert nested.text == "Вложенный текст"
    assert [p.url for p in nested.photos] == ["https://img/fwd.jpg"]


def test_parse_vk_message_wall_post_with_copy_history() -> None:
    repost = SimpleNamespace(
        owner_id=-999,
        id=55,
        text="Оригинальный пост",
        attachments=[
            SimpleNamespace(
                type="photo",
                photo=SimpleNamespace(
                    sizes=[
                        SimpleNamespace(
                            width=1000, height=800, url="https://img/repost.jpg"
                        )
                    ]
                ),
            )
        ],
    )
    wall = SimpleNamespace(
        owner_id=-111,
        id=22,
        text="Комментарий репоста",
        attachments=[
            SimpleNamespace(
                type="video",
                video=SimpleNamespace(owner_id=-111, id=77, title="Клип", image=[]),
            )
        ],
        copy_history=[repost],
    )
    msg = SimpleNamespace(
        text="Гляньте!",
        attachments=[SimpleNamespace(type="wall", wall=wall)],
    )

    owner_ids = collect_wall_owner_ids(msg.attachments)
    assert owner_ids == {-111, -999}

    unified = parse_vk_message(
        msg,
        sender_name="Захар",
        wall_author_names={-111: "Новости", -999: "Мемы"},
    )

    assert unified.text == "Гляньте!"
    assert len(unified.posts) == 2

    first, second = unified.posts
    assert first.author == "Новости"
    assert first.text == "Комментарий репоста"
    assert first.url == "https://vk.com/wall-111_22"
    assert len(first.videos) == 1

    assert second.author == "Мемы"
    assert second.text == "Оригинальный пост"
    assert second.url == "https://vk.com/wall-999_55"
    assert [p.url for p in second.photos] == ["https://img/repost.jpg"]
