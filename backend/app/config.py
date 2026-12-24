"""配置加载（fail-closed，MYSQL-MIGRATION-01）。

敏感项与 MySQL 凭据从 .env / 环境变量读取；缺失、为空或仍为 YOUR_ 占位值时拒绝启动。
本文件不填任何真实值；.env 由项目负责人自行创建且已被 .gitignore 忽略。
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Mapping, Optional, Tuple
import os

_PLACEHOLDER_PREFIX = "YOUR_"
_REQUIRED_SENSITIVE = (
    "SESSION_SECRET",
    "LLM_API_KEY",
    "MYSQL_USER",
    "MYSQL_PASSWORD",
    "MYSQL_DATABASE",
)
_ENV_KEYS = (
    "SESSION_SECRET",
    "LLM_API_KEY",
    "LLM_BASE_URL",
    "LLM_MODEL",
    "STT_API_KEY",
    "TTS_API_KEY",
    "APP_ENV",
    "TOKEN_TTL_SECONDS",
    "PBKDF2_ITERATIONS",
    "LOGIN_RATE_LIMIT",
    "LOGIN_RATE_WINDOW_SECONDS",
    "REGISTRATION_ALLOWED_ROLES",
    # MySQL 8.0 连接配置（MYSQL-MIGRATION-01）
    "MYSQL_HOST",
    "MYSQL_PORT",
    "MYSQL_USER",
    "MYSQL_PASSWORD",
    "MYSQL_DATABASE",
    # LLM / 岗位 / 音频 / PDF / 推荐 / 前端 / 权限配置
    "LLM_PROVIDER",
    "JOB_CREATE_ALLOWED_ROLES",
    "AUDIO_TEMP_DIR",
    "AUDIO_RETENTION_SECONDS",
    "VOICE_PROVIDER",
    "PDF_ENGINE",
    "RECOMMEND_ALLOWED_ROLES",
    "RECOMMEND_DOWNLOAD_LIMIT",
    "FRONTEND_DIR",
    "USAGE_EXPORT_ALLOWED_ROLES",
    "TEACHER_INVITE_CODE",
    "ALLOW_PUBLIC_TEACHER_REGISTRATION",
    "STUDENT_FEATURE_ALLOWED_ROLES",
    # 日志配置（LOGGING-01）
    "LOG_LEVEL",
    "LOG_DIR",
    "LOG_TO_FILE",
    "LOG_BACKUP_DAYS",
    "LOG_SLOW_QUERY_MS",
    "CLIENT_LOG_RATE_LIMIT",
)


class ConfigurationError(RuntimeError):
    """敏感配置或数据库连接配置缺失/为占位值。"""


@dataclass(frozen=True)
class Settings:
    session_secret: str
    llm_api_key: str
    mysql_host: str = "127.0.0.1"
    mysql_port: int = 3306
    mysql_user: str = "root"
    mysql_password: str = ""
    mysql_database: str = "ai_career"
    llm_base_url: str = ""
    llm_model: str = ""
    stt_api_key: str = ""
    tts_api_key: str = ""
    app_env: str = "dev"
    token_ttl_seconds: int = 28800
    pbkdf2_iterations: int = 200_000
    login_rate_limit: int = 10
    login_rate_window_seconds: int = 60
    registration_allowed_roles: Tuple[str, ...] = ()
    teacher_invite_code: str = ""
    allow_public_teacher_registration: bool = False
    student_feature_allowed_roles: Tuple[str, ...] = ("student",)
    llm_provider: str = "mock"
    job_create_allowed_roles: Tuple[str, ...] = ()
    audio_temp_dir: str = "backend/.data/audio_tmp"
    audio_retention_seconds: int = 3600
    voice_provider: str = "mock"
    pdf_engine: str = "playwright"
    recommend_allowed_roles: Tuple[str, ...] = ("teacher",)
    recommend_download_limit: int = 50
    frontend_dir: str = "frontend/static"
    usage_export_allowed_roles: Tuple[str, ...] = ("teacher",)
    # 日志配置（LOGGING-01）
    log_level: str = "INFO"
    log_dir: str = "backend/logs"
    log_to_file: bool = True
    log_backup_days: int = 14
    log_slow_query_ms: int = 200
    client_log_rate_limit: int = 30


def _as_roles(values: Mapping[str, str], key: str) -> Tuple[str, ...]:
    raw = values.get(key, "").strip()
    return tuple(
        item.strip() for item in raw.split(",") if item.strip()
    ) if raw else ()


def resolve_data_path(value: str) -> Path:
    """把配置中的相对路径解析为工作区根下的绝对路径。"""
    path = Path(value)
    return path if path.is_absolute() else Path(__file__).resolve().parents[2] / path


def read_dotenv() -> Dict[str, str]:
    """按 backend/.env、根目录 .env 顺序读取，后者覆盖前者。纯标准库实现。"""
    root = Path(__file__).resolve().parents[2]
    values: Dict[str, str] = {}
    for path in (root / "backend" / ".env", root / ".env"):
        if not path.is_file():
            continue
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, value = line.partition("=")
            values[key.strip()] = value.strip().strip('"').strip("'")
    return values


def _as_int(values: Mapping[str, str], key: str, default: int) -> int:
    raw = values.get(key, "").strip()
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError as exc:
        raise ConfigurationError(f"配置项 {key} 必须为整数") from exc


def load_settings(env: Optional[Mapping[str, str]] = None) -> Settings:
    """加载配置。env 非 None 时以其为唯一来源（便于测试 fail-closed）。

    fail-closed：SESSION_SECRET、LLM_API_KEY、MYSQL_USER、MYSQL_PASSWORD、
    MYSQL_DATABASE 缺失 / 为空 / 仍为 YOUR_ 占位 → 抛异常。
    """
    if env is not None:
        merged: Dict[str, str] = {str(k): str(v) for k, v in env.items()}
    else:
        merged = read_dotenv()
        for key in _ENV_KEYS:
            if key in os.environ:
                merged[key] = os.environ[key]

    for key in _REQUIRED_SENSITIVE:
        value = merged.get(key, "").strip()
        if not value or value.startswith(_PLACEHOLDER_PREFIX):
            raise ConfigurationError(
                f"敏感配置 {key} 缺失或仍为占位值，拒绝启动（fail-closed）"
            )

    mysql_host = merged.get("MYSQL_HOST", "127.0.0.1").strip() or "127.0.0.1"
    mysql_port = _as_int(merged, "MYSQL_PORT", 3306)
    if not (1 <= mysql_port <= 65535):
        raise ConfigurationError("MYSQL_PORT 必须在 1-65535 范围内")

    provider = (merged.get("LLM_PROVIDER", "mock").strip().lower() or "mock")
    if provider not in ("mock", "real"):
        raise ConfigurationError("LLM_PROVIDER 仅支持 mock 或 real")
    voice_provider = (
        merged.get("VOICE_PROVIDER", "mock").strip().lower() or "mock"
    )
    if voice_provider not in ("mock", "real"):
        raise ConfigurationError("VOICE_PROVIDER 仅支持 mock 或 real")
    pdf_engine = merged.get("PDF_ENGINE", "playwright").strip().lower() or "playwright"
    if pdf_engine not in ("playwright", "weasyprint"):
        raise ConfigurationError("PDF_ENGINE 仅支持 playwright 或 weasyprint")

    log_level = (merged.get("LOG_LEVEL", "INFO").strip().upper() or "INFO")
    if log_level not in ("DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"):
        raise ConfigurationError(
            "LOG_LEVEL 仅支持 DEBUG / INFO / WARNING / ERROR / CRITICAL"
        )
    log_to_file_raw = merged.get("LOG_TO_FILE", "true").strip().lower()
    log_to_file = log_to_file_raw not in ("0", "false", "no", "off")
    log_backup_days = _as_int(merged, "LOG_BACKUP_DAYS", 14)
    if log_backup_days < 1 or log_backup_days > 365:
        raise ConfigurationError("LOG_BACKUP_DAYS 必须在 1-365 范围内")
    log_slow_query_ms = _as_int(merged, "LOG_SLOW_QUERY_MS", 200)
    if log_slow_query_ms < 0:
        raise ConfigurationError("LOG_SLOW_QUERY_MS 必须为非负整数")
    client_log_rate_limit = _as_int(merged, "CLIENT_LOG_RATE_LIMIT", 30)
    if client_log_rate_limit < 1:
        raise ConfigurationError("CLIENT_LOG_RATE_LIMIT 必须为正整数")

    return Settings(
        session_secret=merged["SESSION_SECRET"].strip(),
        llm_api_key=merged["LLM_API_KEY"].strip(),
        mysql_host=mysql_host,
        mysql_port=mysql_port,
        mysql_user=merged["MYSQL_USER"].strip(),
        mysql_password=merged["MYSQL_PASSWORD"].strip(),
        mysql_database=merged["MYSQL_DATABASE"].strip(),
        llm_base_url=merged.get("LLM_BASE_URL", "").strip(),
        llm_model=merged.get("LLM_MODEL", "").strip(),
        stt_api_key=merged.get("STT_API_KEY", "").strip(),
        tts_api_key=merged.get("TTS_API_KEY", "").strip(),
        app_env=merged.get("APP_ENV", "dev").strip() or "dev",
        token_ttl_seconds=_as_int(merged, "TOKEN_TTL_SECONDS", 28800),
        pbkdf2_iterations=_as_int(merged, "PBKDF2_ITERATIONS", 200_000),
        login_rate_limit=_as_int(merged, "LOGIN_RATE_LIMIT", 10),
        login_rate_window_seconds=_as_int(
            merged, "LOGIN_RATE_WINDOW_SECONDS", 60
        ),
        registration_allowed_roles=_as_roles(merged, "REGISTRATION_ALLOWED_ROLES"),
        teacher_invite_code=merged.get("TEACHER_INVITE_CODE", "").strip(),
        allow_public_teacher_registration=(
            merged.get("ALLOW_PUBLIC_TEACHER_REGISTRATION", "").strip().lower()
            in ("1", "true", "yes", "on")
        ),
        student_feature_allowed_roles=(
            _as_roles(merged, "STUDENT_FEATURE_ALLOWED_ROLES") or ("student",)
        ),
        llm_provider=provider,
        job_create_allowed_roles=_as_roles(merged, "JOB_CREATE_ALLOWED_ROLES"),
        audio_temp_dir=merged.get("AUDIO_TEMP_DIR", "backend/.data/audio_tmp").strip()
        or "backend/.data/audio_tmp",
        audio_retention_seconds=_as_int(merged, "AUDIO_RETENTION_SECONDS", 3600),
        voice_provider=voice_provider,
        pdf_engine=pdf_engine,
        recommend_allowed_roles=(
            _as_roles(merged, "RECOMMEND_ALLOWED_ROLES") or ("teacher",)
        ),
        recommend_download_limit=_as_int(merged, "RECOMMEND_DOWNLOAD_LIMIT", 50),
        frontend_dir=merged.get("FRONTEND_DIR", "frontend/static").strip()
        or "frontend/static",
        usage_export_allowed_roles=(
            _as_roles(merged, "USAGE_EXPORT_ALLOWED_ROLES") or ("teacher",)
        ),
        log_level=log_level,
        log_dir=merged.get("LOG_DIR", "backend/logs").strip() or "backend/logs",
        log_to_file=log_to_file,
        log_backup_days=log_backup_days,
        log_slow_query_ms=log_slow_query_ms,
        client_log_rate_limit=client_log_rate_limit,
    )
