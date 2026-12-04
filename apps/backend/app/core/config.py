from pathlib import Path
from typing import Any

from urllib.parse import quote

from pydantic import AliasChoices, Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parent.parent.parent


class MainSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=BASE_DIR / ".env",
        env_file_encoding="utf-8",
        case_sensitive=True,
        extra="ignore",
        hide_input_in_errors=True,
        env_ignore_empty=True,
    )

    # Project
    project_name: str = "Fast API Template"
    process_role: str = "api"
    debug: bool = False

    # CORS
    cors_origins: Any = ["*"]

    @field_validator("cors_origins", mode="before")
    @classmethod
    def assemble_cors_origins(cls, v: str | list[str]) -> list[str]:
        if isinstance(v, str) and not v.startswith("["):
            return [i.strip() for i in v.split(",") if i.strip()]
        elif isinstance(v, str) and v.startswith("[") and v.endswith("]"):
            import json

            try:
                parsed = json.loads(v)
                if isinstance(parsed, list):
                    return [str(i).strip() for i in parsed]
            except Exception:
                pass
        elif isinstance(v, list):
            return v
        return v

    # Services
    database_url: str
    database_pool_size: int = Field(default=5, ge=1)
    database_max_overflow: int = Field(default=10, ge=0)
    database_pool_timeout: int = Field(default=30, ge=1)
    database_pool_recycle: int = Field(default=1800, ge=0)

    # RabbitMQ
    rabbitmq_enabled: bool = True
    amqp_url: str | None = None
    rabbitmq_default_exchange: str = "app.events"
    rabbitmq_default_exchange_type: str = "direct"
    rabbitmq_default_queue: str = "app.events.default"
    rabbitmq_default_routing_key: str = "app.events.default"
    rabbitmq_prefetch_count: int = Field(default=10, ge=1)
    rabbitmq_consumer_enabled: bool = True
    rabbitmq_publish_timeout: int = Field(default=5, ge=1)
    rabbitmq_reconnect_interval: int = Field(default=5, ge=1)
    rabbitmq_outbox_poll_interval: float = Field(default=1.0, gt=0)
    rabbitmq_outbox_batch_size: int = Field(default=100, ge=1)
    rabbitmq_outbox_lease_seconds: int = Field(default=60, ge=5)
    rabbitmq_outbox_retry_max_seconds: int = Field(default=300, ge=1)
    rabbitmq_debug_endpoints_enabled: bool = False

    # Storage
    s3_endpoint: str = "s3-proxy:8333"
    s3_access_key: str = Field(default="", validation_alias=AliasChoices("s3_access_key", "minio_access_key"))
    s3_secret_key: str = Field(default="", validation_alias=AliasChoices("s3_secret_key", "minio_secret_key"))
    s3_bucket: str = Field(default="", validation_alias=AliasChoices("s3_bucket", "minio_bucket"))
    s3_secure: bool = Field(default=False, validation_alias=AliasChoices("s3_secure", "minio_secure"))
    # Лимиты проверяются по фактическому размеру уже принятого multipart-файла.
    file_upload_max_size_bytes: int = Field(default=20 * 1024 * 1024, ge=1)
    chat_upload_max_size_bytes: int = Field(default=20 * 1024 * 1024, ge=1)
    newsletter_upload_max_size_bytes: int = Field(default=20 * 1024 * 1024, ge=1)

    # taskiq
    taskiq_enabled: bool = False
    # Redis (taskiq result backend + schedule source).
    # Единый источник пароля — redis_password; redis_url собирается ниже (@property).
    # Хост/порт/db по умолчанию рассчитаны на docker-сеть (имя сервиса `redis`).
    redis_host: str = "redis"
    redis_port: int = 6379
    redis_db: int = 0
    redis_password: str | None = None
    taskiq_schedule_prefix: str = "schedule"
    taskiq_debug_endpoints_enabled: bool = False

    # Newsletter
    # Размер чанка рассылки: бэкенд режет аудиторию на пачки по N получателей
    # и публикует одно RMQ-сообщение на пачку (см. план chunking+idempotency).
    newsletter_chunk_size: int = Field(default=500, ge=1)

    # Drip newsletters (капельные рассылки по состоянию пользователя).
    # Требуют taskiq_enabled=true и запущенных процессов worker + scheduler.
    broadcast_enabled: bool = False
    drip_enabled: bool = False
    # Единый часовой пояс, в котором трактуется send_time правил рассылки.
    drip_timezone: str = "Europe/Kyiv"
    # Окно «догона»: насколько поздно после due-времени ещё можно отправить
    # (защита от простоя планировщика). Позже окна — отправка пропускается.
    drip_catchup_seconds: int = Field(default=21600, ge=60)

    @field_validator("drip_timezone")
    @classmethod
    def validate_drip_timezone(cls, v: str) -> str:
        from zoneinfo import ZoneInfo

        ZoneInfo(v)  # падаем на старте при опечатке в имени зоны
        return v

    # Auth / Security
    # Bootstrap-админ создаётся при старте, если такого ещё нет (см. lifecycle).
    admin_username: str | None = None
    admin_password: str | None = None
    # Секрет для подписи JWT. Обязателен; генерируется случайно и хранится в .env.
    jwt_secret_key: str = ""
    jwt_algorithm: str = "HS256"
    # TTL access-токена в минутах (по умолчанию 12 часов).
    jwt_access_token_expire_minutes: int = Field(default=720, ge=1)
    # Login ограничивается одновременно по IP и по паре IP+username.
    admin_login_rate_limit_attempts: int = Field(default=5, ge=1)
    admin_login_rate_limit_ip_attempts: int = Field(default=20, ge=1)
    admin_login_rate_limit_window_seconds: int = Field(default=300, ge=1)
    # X-Forwarded-For учитывается только от контролируемых reverse proxy.
    admin_login_trusted_proxy_cidrs: Any = [
        "127.0.0.1/32",
        "::1/128",
        "10.0.0.0/8",
        "172.16.0.0/12",
        "192.168.0.0/16",
    ]
    # Общий статический токен для server-to-server вызовов (юзер-бот → backend).
    # Если None — сервисные эндпоинты отклоняют любые запросы по X-Service-Token.
    service_token: str | None = None
    # Токен бота для валидации Telegram initData
    user_bot: str | None = None
    # Telegram рекомендует дополнительно ограничивать срок жизни подписанных данных.
    telegram_init_data_max_age_seconds: int = Field(default=3600, ge=60)
    # Публичные заявки ограничиваются по IP и по паре IP+Telegram user id.
    public_requisition_rate_limit_attempts: int = Field(default=3, ge=1)
    public_requisition_rate_limit_ip_attempts: int = Field(default=10, ge=1)
    public_requisition_rate_limit_window_seconds: int = Field(default=300, ge=1)

    @field_validator("admin_login_trusted_proxy_cidrs", mode="before")
    @classmethod
    def assemble_trusted_proxy_cidrs(cls, v: str | list[str]) -> list[str]:
        if isinstance(v, str):
            return [item.strip() for item in v.split(",") if item.strip()]
        return v

    @model_validator(mode="after")
    def validate_release_settings(self):
        import re

        from sqlalchemy.engine import make_url
        try:
            url = make_url(self.database_url)
            valid_db = url.drivername == "postgresql+asyncpg" and bool(url.database)
        except Exception:
            valid_db = False
        if not valid_db:
            raise ValueError("Invalid database_url")
        if not re.fullmatch(r"[a-zA-Z0-9.-]+(:[0-9]{1,5})?", self.s3_endpoint) or self.s3_endpoint.split(":")[0] == "minio":
            raise ValueError("Invalid s3_endpoint; specify the S3 proxy, not legacy MinIO")
        if self.process_role == "task":
            return self
        if not self.s3_bucket:
            raise ValueError("Set s3_bucket")
        for name, minimum in (("jwt_secret_key", 32), ("service_token", 32), ("s3_access_key", 8), ("s3_secret_key", 24), ("admin_password", 12)):
            value = getattr(self, name)
            if name == "admin_password" and value is None:
                continue
            if not value or len(value.strip()) < minimum or len(set(value)) < 5 or value.lower().startswith(("change-me", "replace-", "your-")):
                raise ValueError(f"Set a unique random {name}")
        if self.admin_password and len(self.admin_password.encode()) > 72:
            raise ValueError("admin_password exceeds bcrypt byte limit")
        return self

    @property
    def redis_url(self) -> str | None:
        """Строка подключения к Redis, собранная из единого redis_password.

        Возвращает None, если пароль не задан, — taskiq трактует это как
        «Redis не настроен» (сохраняем прежний контракт bool(redis_url))."""
        if not self.redis_password:
            return None
        return (
            f"redis://:{quote(self.redis_password, safe='')}@"
            f"{self.redis_host}:{self.redis_port}/{self.redis_db}"
        )


settings = MainSettings()
