from __future__ import annotations

from pathlib import Path

import yaml
from pydantic import BaseModel, Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from src.core.models import Endpoint, PlatformType


class EnvSecrets(BaseSettings):
    """Секреты и системные настройки, загружаемые из .env / переменных окружения."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    vk_token: SecretStr | None = Field(default=None, alias="VK_TOKEN")
    telegram_token: SecretStr | None = Field(default=None, alias="TELEGRAM_TOKEN")
    log_level: str = Field(default="INFO", alias="LOG_LEVEL")
    ytdlp_cookies_file: str | None = Field(default=None, alias="YTDLP_COOKIES_FILE")
    ytdlp_cookies_from_browser: str | None = Field(
        default="firefox", alias="YTDLP_COOKIES_FROM_BROWSER"
    )


class RouteConfig(BaseModel):
    """Описание одного маршрута пересылки сообщений."""

    name: str = Field(..., min_length=1, description="Уникальное имя маршрута")
    source: Endpoint
    target: Endpoint

    @field_validator("name")
    @classmethod
    def _strip_name(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("Имя маршрута не может быть пустым")
        return stripped

    @model_validator(mode="after")
    def _prevent_self_loop(self) -> RouteConfig:
        if self.source == self.target:
            raise ValueError(
                f"Маршрут '{self.name}' указывает на один и тот же чат в source и target "
                f"({self.source.type}:{self.source.chat_id})"
            )
        return self


class RoutingConfig(BaseModel):
    """Секция маршрутизации чатов, загружаемая из config.yaml."""

    routes: list[RouteConfig] = Field(..., min_length=1)

    @model_validator(mode="after")
    def _validate_uniqueness(self) -> RoutingConfig:
        seen_names: set[str] = set()
        seen_pairs: set[tuple[Endpoint, Endpoint]] = set()
        for route in self.routes:
            if route.name in seen_names:
                raise ValueError(f"Дублирующееся имя маршрута: '{route.name}'")
            seen_names.add(route.name)

            pair = (route.source, route.target)
            if pair in seen_pairs:
                raise ValueError(
                    f"Дублирующийся маршрут: {route.source.type}:{route.source.chat_id} -> "
                    f"{route.target.type}:{route.target.chat_id}"
                )
            seen_pairs.add(pair)
        return self


class AppConfig(BaseModel):
    """Единая валидированная конфигурация приложения."""

    vk_token: SecretStr | None = None
    telegram_token: SecretStr | None = None
    log_level: str = "INFO"
    routes: list[RouteConfig]
    ytdlp_cookies_file: str | None = None
    ytdlp_cookies_from_browser: str | None = "firefox"

    @property
    def used_platforms(self) -> set[PlatformType]:
        platforms: set[PlatformType] = set()
        for route in self.routes:
            platforms.add(route.source.type)
            platforms.add(route.target.type)
        return platforms


def load_config(
    yaml_path: Path | str = "config.yaml",
    env_file: Path | str | None = ".env",
) -> AppConfig:
    """Загружает и валидирует конфигурацию из .env и config.yaml."""
    yaml_file = Path(yaml_path)
    if not yaml_file.is_file():
        raise FileNotFoundError(
            f"Файл конфигурации '{yaml_file}' не найден. "
            "Скопируйте config.yaml.example в config.yaml и укажите маршруты."
        )

    raw_yaml = yaml.safe_load(yaml_file.read_text(encoding="utf-8"))
    if not isinstance(raw_yaml, dict):
        raise ValueError(
            f"Файл '{yaml_file}' должен содержать YAML-словарь с секцией routes."
        )

    routing = RoutingConfig.model_validate(raw_yaml)

    env_kwargs: dict[str, object] = {}
    if env_file is not None:
        env_kwargs["_env_file"] = str(env_file)
    secrets = EnvSecrets(**env_kwargs)  # type: ignore[arg-type]

    used_platforms: set[PlatformType] = set()
    for route in routing.routes:
        used_platforms.add(route.source.type)
        used_platforms.add(route.target.type)

    if "vk" in used_platforms and (
        secrets.vk_token is None or not secrets.vk_token.get_secret_value().strip()
    ):
        raise ValueError(
            "В маршрутах используется платформа 'vk', но не задана переменная окружения VK_TOKEN."
        )

    if "telegram" in used_platforms and (
        secrets.telegram_token is None
        or not secrets.telegram_token.get_secret_value().strip()
    ):
        raise ValueError(
            "В маршрутах используется платформа 'telegram', но не задана переменная окружения TELEGRAM_TOKEN."
        )

    raw_browser = (secrets.ytdlp_cookies_from_browser or "").strip()
    cookies_from_browser = (
        None if not raw_browser or raw_browser.lower() == "none" else raw_browser
    )

    return AppConfig(
        vk_token=secrets.vk_token,
        telegram_token=secrets.telegram_token,
        log_level=secrets.log_level.upper(),
        routes=routing.routes,
        ytdlp_cookies_file=(secrets.ytdlp_cookies_file or "").strip() or None,
        ytdlp_cookies_from_browser=cookies_from_browser,
    )
