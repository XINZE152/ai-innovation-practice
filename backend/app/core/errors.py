"""统一响应信封与错误码枚举骨架。

契约见 docs/api/auth.md §0。所有响应（含错误）统一为
{"code": str, "message": str, "trace_id": str, "data": object}：
- 成功：code = "OK"
- 失败：code = "E_*"（见 ErrorCode）

本模块只使用标准库，便于在第三方依赖缺失时仍可验证（见 docs/决策记录.md §6.2）。
错误码为骨架：本次仅定义 R-01 需要的码，其余业务码由后续模块扩展。
"""
from __future__ import annotations

from enum import Enum
from typing import Any, Dict, Optional
import uuid

SUCCESS_CODE = "OK"
SUCCESS_MESSAGE = "success"


class ErrorCode(str, Enum):
    INVALID_PARAM = "E_INVALID_PARAM"
    UNAUTHORIZED = "E_UNAUTHORIZED"
    FORBIDDEN = "E_FORBIDDEN"
    USER_ALREADY_EXISTS = "E_USER_ALREADY_EXISTS"
    INVALID_CREDENTIALS = "E_INVALID_CREDENTIALS"
    TOKEN_INVALID = "E_TOKEN_INVALID"
    TOKEN_EXPIRED = "E_TOKEN_EXPIRED"
    RATE_LIMITED = "E_RATE_LIMITED"
    INTERNAL_ERROR = "E_INTERNAL_ERROR"
    # D2：R-02 企业需求录入 / R-03 技能分析
    JOB_ALREADY_EXISTS = "E_JOB_ALREADY_EXISTS"
    JOB_NOT_FOUND = "E_JOB_NOT_FOUND"
    LLM_UNAVAILABLE = "E_LLM_UNAVAILABLE"
    JD_TOO_SHORT = "E_JD_TOO_SHORT"
    # D3：二/4 技能自评、二/5 简历、二/6 语音面试
    PROFILE_NOT_FOUND = "E_PROFILE_NOT_FOUND"
    RESUME_NOT_FOUND = "E_RESUME_NOT_FOUND"
    RESUME_TOO_LONG = "E_RESUME_TOO_LONG"
    PDF_ENGINE_UNAVAILABLE = "E_PDF_ENGINE_UNAVAILABLE"
    INTERVIEW_NOT_FOUND = "E_INTERVIEW_NOT_FOUND"
    INTERVIEW_INVALID_STATE = "E_INTERVIEW_INVALID_STATE"
    AUDIO_CONSENT_REQUIRED = "E_AUDIO_CONSENT_REQUIRED"
    AUDIO_INVALID = "E_AUDIO_INVALID"
    VOICE_PROVIDER_UNAVAILABLE = "E_VOICE_PROVIDER_UNAVAILABLE"
    # D4：二/7 推荐与批量下载
    TOO_MANY_STUDENTS = "E_TOO_MANY_STUDENTS"
    NO_AUTHORIZED_STUDENT = "E_NO_AUTHORIZED_STUDENT"


def _resolve_trace_id(trace_id: Optional[str]) -> str:
    if trace_id:
        return trace_id
    from app.core.logging_config import get_trace_id

    return get_trace_id() or uuid.uuid4().hex


class ApiError(Exception):
    """业务异常。message 只写可对外展示的信息，不暴露系统内部细节。"""

    def __init__(
        self,
        code: ErrorCode,
        message: str,
        http_status: int = 400,
        data: Optional[Dict[str, Any]] = None,
        trace_id: Optional[str] = None,
    ) -> None:
        self.code = code
        self.message = message
        self.http_status = http_status
        self.data: Dict[str, Any] = dict(data or {})
        self.trace_id = _resolve_trace_id(trace_id)
        super().__init__(message)

    def to_response(self) -> Dict[str, Any]:
        return {
            "code": self.code.value,
            "message": self.message,
            "trace_id": self.trace_id,
            "data": self.data,
        }


def success(data: Any = None, trace_id: Optional[str] = None) -> Dict[str, Any]:
    """构造成功响应信封。data 恒为对象，无数据时为 {}。"""
    return {
        "code": SUCCESS_CODE,
        "message": SUCCESS_MESSAGE,
        "trace_id": _resolve_trace_id(trace_id),
        "data": {} if data is None else data,
    }
