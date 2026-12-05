from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import ValidationError

from src.config import load_config


def test_load_config_routes_success(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("VK_TOKEN", raising=False)
    monkeypatch.delenv("TELEGRAM_TOKEN", raising=False)
    monkeypatch.delenv("LOG_LEVEL", raising=False)

    env_file = tmp_path / ".env"
    env_file.write_text(
        "VK_TOKEN=vk_secret_123\nTELEGRAM_TOKEN=tg_secret_456\nLOG_LEVEL=debug\n",
        encoding="utf-8",
    )

    yaml_file = tmp_path / "config.yaml"
    yaml_file.write_text(
        """
routes:
  - name: vk-to-tg
    source:
      type: vk
      chat_id: 2000000005
    target:
      type: telegram
      chat_id: -1009876543210
  - name: tg-to-vk
    source:
      type: telegram
      chat_id: -1009876543210
    target:
      type: vk
      chat_id: 2000000005
""",
        encoding="utf-8",
    )

    cfg = load_config(yaml_path=yaml_file, env_file=env_file)

    assert cfg.vk_token is not None
    assert cfg.vk_token.get_secret_value() == "vk_secret_123"
    assert cfg.telegram_token is not None
    assert cfg.telegram_token.get_secret_value() == "tg_secret_456"
    assert cfg.log_level == "DEBUG"
    assert len(cfg.routes) == 2
    assert cfg.routes[0].name == "vk-to-tg"
    assert cfg.routes[0].source.type == "vk"
    assert cfg.routes[0].source.chat_id == 2000000005
    assert cfg.routes[0].target.type == "telegram"
    assert cfg.routes[0].target.chat_id == -1009876543210


def test_load_config_missing_yaml(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        load_config(yaml_path=tmp_path / "missing.yaml", env_file=None)


def test_load_config_rejects_self_loop(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("VK_TOKEN", raising=False)
    monkeypatch.delenv("TELEGRAM_TOKEN", raising=False)

    yaml_file = tmp_path / "config.yaml"
    yaml_file.write_text(
        """
routes:
  - name: loop
    source:
      type: vk
      chat_id: 2000000001
    target:
      type: vk
      chat_id: 2000000001
""",
        encoding="utf-8",
    )

    with pytest.raises(ValidationError):
        load_config(yaml_path=yaml_file, env_file=tmp_path / "missing.env")


def test_load_config_rejects_duplicate_names(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("VK_TOKEN", raising=False)
    monkeypatch.delenv("TELEGRAM_TOKEN", raising=False)

    yaml_file = tmp_path / "config.yaml"
    yaml_file.write_text(
        """
routes:
  - name: same
    source:
      type: vk
      chat_id: 2000000001
    target:
      type: telegram
      chat_id: -1001
  - name: same
    source:
      type: telegram
      chat_id: -1001
    target:
      type: vk
      chat_id: 2000000001
""",
        encoding="utf-8",
    )

    with pytest.raises(ValidationError):
        load_config(yaml_path=yaml_file, env_file=tmp_path / "missing.env")


def test_load_config_requires_token_only_for_used_platforms(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("VK_TOKEN", raising=False)
    monkeypatch.delenv("TELEGRAM_TOKEN", raising=False)

    env_file = tmp_path / ".env"
    env_file.write_text("VK_TOKEN=vk_only_secret\n", encoding="utf-8")

    yaml_file = tmp_path / "config.yaml"
    yaml_file.write_text(
        """
routes:
  - name: vk-to-vk
    source:
      type: vk
      chat_id: 2000000001
    target:
      type: vk
      chat_id: 2000000002
""",
        encoding="utf-8",
    )

    cfg = load_config(yaml_path=yaml_file, env_file=env_file)
    assert cfg.vk_token is not None
    assert cfg.telegram_token is None


def test_load_config_missing_required_token_raises(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("VK_TOKEN", raising=False)
    monkeypatch.delenv("TELEGRAM_TOKEN", raising=False)

    env_file = tmp_path / ".env"
    env_file.write_text("VK_TOKEN=vk_only_secret\n", encoding="utf-8")

    yaml_file = tmp_path / "config.yaml"
    yaml_file.write_text(
        """
routes:
  - name: vk-to-tg
    source:
      type: vk
      chat_id: 2000000001
    target:
      type: telegram
      chat_id: -1001
""",
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="TELEGRAM_TOKEN"):
        load_config(yaml_path=yaml_file, env_file=env_file)
