"""前端错误日志上报路由（LOGGING-01）：POST /api/v1/logs/client。

安全与防刷设计：
- 允许匿名上报（覆盖登录/注册页报错）；若带有效 Bearer Token 自动关联 user_id / role；
- 按客户端 IP 滑动窗口限流（默认每分钟 30 次），超限返回 429 E_RATE_LIMITED；
- 严格校验并截断字段，折叠控制字符防 CRLF 注入，对消息与堆栈做敏感凭据脱敏。
"""
from __future__ import annotations

from collections import deque
import logging
import threading
import time
from typing import Any, Deque, Dict, Optional, Tuple

from app.api.auth import dispatch
from app.core.errors import ApiError, ErrorCode, success
from app.core.logging_config import get_client_ip, sanitize_text, set_user_context
from app.core.security import parse_bearer
from app.schemas.common import Envelope, to_dict
from app.schemas.logs import ClientLogRequest

logger = logging.getLogger("app.client")

Response = Tuple[int, Dict[str, Any]]

_ALLOWED_LEVELS = frozenset({"error", "warn", "info"})
_MAX_EVENT_LEN = 64
_MAX_MESSAGE_LEN = 500
_MAX_PAGE_LEN = 200
_MAX_SOURCE_LEN = 200
_MAX_STACK_LEN = 2000
_MAX_TRACE_LEN = 64


class _IpRateLimiter:
    """按客户端 IP 的滑动窗口限流器（进程内线程安全）。"""

    def __init__(self, limit: int = 30, window_seconds: int = 60) -> None:
        self._limit = max(1, int(limit))
        self._window = max(1, int(window_seconds))
        self._buckets: Dict[str, Deque[float]] = {}
        self._lock = threading.Lock()

    def check(self, client_ip: str) -> None:
        key = client_ip or "unknown"
        now = time.monotonic()
        cutoff = now - self._window
        with self._lock:
            bucket = self._buckets.get(key)
            if bucket is None:
                bucket = deque()
                self._buckets[key] = bucket
            while bucket and bucket[0] <= cutoff:
                bucket.popleft()
            if len(bucket) >= self._limit:
                raise ApiError(
                    ErrorCode.RATE_LIMITED,
                    "前端日志上报过于频繁，请稍后再试",
                    429,
                )
            bucket.append(now)
            # 防止长时间运行导致冷门 IP key 无限累积
            if len(self._buckets) > 2048:
                stale = [k for k, q in self._buckets.items() if not q or q[-1] <= cutoff]
                for k in stale:
                    self._buckets.pop(k, None)


def _clean_required(raw: Any, name: str, max_len: int) -> str:
    if not isinstance(raw, str) or not raw.strip():
        raise ApiError(ErrorCode.INVALID_PARAM, f"参数 {name} 不能为空", 422)
    cleaned = sanitize_text(raw.strip(), single_line=True)
    if len(cleaned) > max_len:
        raise ApiError(
            ErrorCode.INVALID_PARAM,
            f"参数 {name} 长度不能超过 {max_len} 字符",
            422,
        )
    return cleaned


def _clean_optional(raw: Any, max_len: int) -> str:
    if raw is None:
        return ""
    text = sanitize_text(str(raw).strip(), single_line=True)
    return text[:max_len]


def report_client_log_handler(
    payload: Any,
    client_ip: str,
    limiter: _IpRateLimiter,
    authorization: Optional[str] = None,
    token_service: Any = None,
) -> Response:
    limiter.check(client_ip)

    if authorization and token_service is not None:
        try:
            token = parse_bearer(authorization)
            principal = token_service.verify(token)
            set_user_context(principal.user_id, principal.role.value)
        except Exception:  # noqa: BLE001
            # 令牌过期/无效时不阻断前端报错上报，按匿名记录
            pass

    data = to_dict(payload)
    level = str(data.get("level") or "error").strip().lower()
    if level not in _ALLOWED_LEVELS:
        raise ApiError(
            ErrorCode.INVALID_PARAM,
            "参数 level 仅支持 error / warn / info",
            422,
        )

    event = _clean_required(data.get("event"), "event", _MAX_EVENT_LEN)
    message = _clean_required(data.get("message"), "message", _MAX_MESSAGE_LEN)
    page_raw = _clean_required(data.get("page"), "page", _MAX_PAGE_LEN)
    # 剥离 query 参数，防止 URL 中意外携带敏感值
    page = page_raw.split("?", 1)[0].split("#", 1)[0] or "/"

    source = _clean_optional(data.get("source"), _MAX_SOURCE_LEN)
    stack = _clean_optional(data.get("stack"), _MAX_STACK_LEN)
    client_trace_id = _clean_optional(data.get("client_trace_id"), _MAX_TRACE_LEN)

    line = data.get("line")
    col = data.get("col")
    if line is not None and not isinstance(line, int):
        raise ApiError(ErrorCode.INVALID_PARAM, "参数 line 必须为整数", 422)
    if col is not None and not isinstance(col, int):
        raise ApiError(ErrorCode.INVALID_PARAM, "参数 col 必须为整数", 422)

    fields: Dict[str, Any] = {
        "event": event,
        "page": page,
    }
    if source:
        fields["source"] = source
    if line is not None:
        fields["line"] = line
    if col is not None:
        fields["col"] = col
    if client_trace_id:
        fields["client_trace_id"] = client_trace_id
    if stack:
        fields["stack"] = stack

    log_msg = f"client.{event} page={page} msg={message}"
    if level == "error":
        logger.error(log_msg, extra={"fields": fields})
    elif level == "warn":
        logger.warning(log_msg, extra={"fields": fields})
    else:
        logger.info(log_msg, extra={"fields": fields})

    return 200, success({"accepted": True})


def attach_routes(app: Any, runtime: Any) -> None:
    """FastAPI 适配层：挂载前端错误上报接口。"""
    from fastapi import APIRouter, Header
    from fastapi.responses import JSONResponse

    router = APIRouter(prefix="/api/v1/logs", tags=["LOGGING-01 logs"])
    limiter = _IpRateLimiter(
        limit=runtime.settings.client_log_rate_limit,
        window_seconds=60,
    )

    @router.post("/client", response_model=Envelope)
    def report_client_log(
        body: ClientLogRequest,
        authorization: Optional[str] = Header(default=None, alias="Authorization"),
    ):
        status, payload = dispatch(
            report_client_log_handler,
            body,
            get_client_ip() or "unknown",
            limiter,
            authorization,
            runtime.tokens,
        )
        return JSONResponse(status_code=status, content=payload)

    app.include_router(router)
