"""全链路日志配置与请求上下文管理（LOGGING-01）。

纯 Python 标准库实现，零第三方依赖：
- contextvars 贯穿单次请求的 trace_id / user_id / user_role / client_ip；
- 控制台输出人类可读文本，文件输出结构化 JSON Lines（双文件：app.log 全量 + error.log 仅 WARNING/ERROR，按天轮转）；
- 内置脱敏规则，防止密码、密钥、Bearer Token 误入日志（PROJECT_RULES.md 3.2）。
"""
from __future__ import annotations

from contextvars import ContextVar, Token
from datetime import datetime
import json
import logging
from logging.handlers import TimedRotatingFileHandler
import re
import sys
import threading
from typing import Any, Dict, Optional, Tuple

from app.config import Settings, resolve_data_path

_REQUEST_CTX_VAR: ContextVar[Optional[Dict[str, str]]] = ContextVar(
    "log_request_ctx", default=None
)

_CONFIG_LOCK = threading.RLock()

_VALID_TRACE_ID_RE = re.compile(r"^[A-Za-z0-9_-]{8,64}$")
_BEARER_RE = re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._\-~+/=]+")
_SENSITIVE_KV_RE = re.compile(
    r"(?i)\b(password|passwd|password_hash|secret|session_secret|api_key|"
    r"llm_api_key|stt_api_key|tts_api_key|mysql_password|authorization|token)"
    r"(\s*[=:]\s*)([^\s,;\"'\]\}]+)"
)
_SENSITIVE_FIELD_KEYS = frozenset(
    {
        "password",
        "passwd",
        "password_hash",
        "secret",
        "session_secret",
        "api_key",
        "llm_api_key",
        "stt_api_key",
        "tts_api_key",
        "mysql_password",
        "authorization",
        "token",
        "audio",
        "audio_bytes",
        "transcript",
    }
)


def is_valid_trace_id(value: Optional[str]) -> bool:
    return bool(value and _VALID_TRACE_ID_RE.match(value))


def get_trace_id() -> str:
    ctx = _REQUEST_CTX_VAR.get()
    return ctx["trace_id"] if ctx is not None else ""


def set_trace_id(trace_id: str) -> Token[Optional[Dict[str, str]]]:
    ctx = _REQUEST_CTX_VAR.get()
    if ctx is not None:
        ctx["trace_id"] = trace_id
        return _REQUEST_CTX_VAR.set(ctx)
    return _REQUEST_CTX_VAR.set(
        {"trace_id": trace_id, "user_id": "", "user_role": "", "client_ip": ""}
    )


def get_user_id() -> str:
    ctx = _REQUEST_CTX_VAR.get()
    return ctx["user_id"] if ctx is not None else ""


def get_user_role() -> str:
    ctx = _REQUEST_CTX_VAR.get()
    return ctx["user_role"] if ctx is not None else ""


def get_client_ip() -> str:
    ctx = _REQUEST_CTX_VAR.get()
    return ctx["client_ip"] if ctx is not None else ""


def set_user_context(user_id: str, role: str) -> None:
    """在当前请求上下文中记录操作者身份；跨 FastAPI 同步线程池对中间件可见。"""
    ctx = _REQUEST_CTX_VAR.get()
    if ctx is not None:
        ctx["user_id"] = str(user_id or "")
        ctx["user_role"] = str(role or "")


def bind_request_context(
    trace_id: str, client_ip: str = ""
) -> Token[Optional[Dict[str, str]]]:
    return _REQUEST_CTX_VAR.set(
        {
            "trace_id": trace_id,
            "user_id": "",
            "user_role": "",
            "client_ip": client_ip,
        }
    )


def reset_request_context(token: Token[Optional[Dict[str, str]]]) -> None:
    _REQUEST_CTX_VAR.reset(token)


def sanitize_text(value: Any, *, single_line: bool = False) -> str:
    """对日志文本做凭据脱敏；single_line=True 时折叠换行防 CRLF 注入。"""
    text = str(value if value is not None else "")
    text = _BEARER_RE.sub("Bearer ***", text)
    text = _SENSITIVE_KV_RE.sub(r"\1\2***", text)
    if single_line:
        text = text.replace("\r", " ").replace("\n", " ")
    return text


def sanitize_fields(fields: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """对结构化附加字段执行键名敏感过滤与值脱敏。"""
    if not fields:
        return {}
    cleaned: Dict[str, Any] = {}
    for key, val in fields.items():
        key_str = str(key)
        if key_str.lower() in _SENSITIVE_FIELD_KEYS:
            cleaned[key_str] = "***"
        elif isinstance(val, dict):
            cleaned[key_str] = sanitize_fields(val)
        elif isinstance(val, (int, float, bool)) or val is None:
            cleaned[key_str] = val
        else:
            cleaned[key_str] = sanitize_text(val, single_line=True)
    return cleaned


class ContextFilter(logging.Filter):
    """自动把当前请求的 trace_id / user_id / user_role / client_ip 注入 LogRecord。"""

    def filter(self, record: logging.LogRecord) -> bool:
        ctx = _REQUEST_CTX_VAR.get()
        record.trace_id = (ctx["trace_id"] if ctx else "") or "-"
        record.user_id = (ctx["user_id"] if ctx else "") or "-"
        record.user_role = (ctx["user_role"] if ctx else "") or "-"
        record.client_ip = (ctx["client_ip"] if ctx else "") or "-"
        return True


class ConsoleFormatter(logging.Formatter):
    """控制台人类可读格式。"""

    def format(self, record: logging.LogRecord) -> str:
        ts = datetime.fromtimestamp(record.created).astimezone().strftime(
            "%Y-%m-%d %H:%M:%S.%f"
        )[:-3]
        trace_id = getattr(record, "trace_id", "-")
        user_id = getattr(record, "user_id", "-")
        msg = sanitize_text(record.getMessage(), single_line=True)
        extra_fields = getattr(record, "fields", None)
        suffix = ""
        if isinstance(extra_fields, dict) and extra_fields:
            safe_fields = sanitize_fields(extra_fields)
            pairs = [f"{k}={v}" for k, v in safe_fields.items()]
            suffix = " | " + " ".join(pairs)
        line = (
            f"{ts} | {record.levelname:<8} | {record.name} | "
            f"trace={trace_id} | user={user_id} | {msg}{suffix}"
        )
        if record.exc_info:
            exc_text = sanitize_text(self.formatException(record.exc_info))
            line = f"{line}\n{exc_text}"
        return line


class JsonLineFormatter(logging.Formatter):
    """落盘结构化 JSON Lines 格式，每行一条完整 JSON 记录。"""

    def format(self, record: logging.LogRecord) -> str:
        ts = datetime.fromtimestamp(record.created).astimezone().isoformat(
            timespec="milliseconds"
        )
        entry: Dict[str, Any] = {
            "timestamp": ts,
            "level": record.levelname,
            "logger": record.name,
            "trace_id": getattr(record, "trace_id", "-"),
            "user_id": getattr(record, "user_id", "-"),
            "user_role": getattr(record, "user_role", "-"),
            "client_ip": getattr(record, "client_ip", "-"),
            "message": sanitize_text(record.getMessage(), single_line=True),
        }
        extra_fields = getattr(record, "fields", None)
        if isinstance(extra_fields, dict) and extra_fields:
            entry["fields"] = sanitize_fields(extra_fields)
        if record.exc_info:
            entry["exception"] = sanitize_text(self.formatException(record.exc_info))
        return json.dumps(entry, ensure_ascii=False, default=str)


def _clear_handlers(target: logging.Logger) -> None:
    for handler in list(target.handlers):
        target.removeHandler(handler)
        try:
            handler.flush()
            handler.close()
        except Exception:  # noqa: BLE001
            pass


def shutdown_logging() -> None:
    """释放 app 命名空间下的所有日志句柄（便于测试清理临时目录）。"""
    with _CONFIG_LOCK:
        _clear_handlers(logging.getLogger("app"))


def configure_logging(settings: Settings) -> logging.Logger:
    """根据 Settings 幂等初始化 `app` 命名空间日志管线。"""
    level = getattr(logging, settings.log_level.upper(), logging.INFO)
    ctx_filter = ContextFilter()

    with _CONFIG_LOCK:
        app_logger = logging.getLogger("app")
        _clear_handlers(app_logger)
        app_logger.setLevel(level)
        app_logger.propagate = False

        console_handler = logging.StreamHandler(sys.stdout)
        console_handler.setLevel(level)
        console_handler.setFormatter(ConsoleFormatter())
        console_handler.addFilter(ctx_filter)
        app_logger.addHandler(console_handler)

        if settings.log_to_file:
            log_dir = resolve_data_path(settings.log_dir)
            log_dir.mkdir(parents=True, exist_ok=True)
            json_formatter = JsonLineFormatter()

            all_handler = TimedRotatingFileHandler(
                filename=str(log_dir / "app.log"),
                when="midnight",
                interval=1,
                backupCount=settings.log_backup_days,
                encoding="utf-8",
                delay=True,
            )
            all_handler.setLevel(level)
            all_handler.setFormatter(json_formatter)
            all_handler.addFilter(ctx_filter)
            app_logger.addHandler(all_handler)

            err_handler = TimedRotatingFileHandler(
                filename=str(log_dir / "error.log"),
                when="midnight",
                interval=1,
                backupCount=settings.log_backup_days,
                encoding="utf-8",
                delay=True,
            )
            err_handler.setLevel(logging.WARNING)
            err_handler.setFormatter(json_formatter)
            err_handler.addFilter(ctx_filter)
            app_logger.addHandler(err_handler)

        return app_logger
