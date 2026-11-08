"""公共 Schema：统一响应信封与请求对象转 dict（D2-01）。

Envelope 供 FastAPI 的 response_model 使用（2.1.1 第 124 行）；
依赖缺失时置为 None，业务层与 handler 测试不受影响。
"""
from __future__ import annotations

from dataclasses import asdict, is_dataclass
from typing import Any, Dict

try:
    from pydantic import BaseModel, Field

    _HAS_PYDANTIC = True
except ImportError:
    _HAS_PYDANTIC = False


if _HAS_PYDANTIC:

    class Envelope(BaseModel):
        """统一响应信封：所有接口（含错误）均返回此结构。"""

        code: str = Field(..., description="OK 或 E_* 业务码")
        message: str = Field(..., description="可读信息")
        trace_id: str = Field(..., description="排障关联 ID")
        data: Dict[str, Any] = Field(default_factory=dict, description="业务数据")

else:
    Envelope = None  # type: ignore[assignment,misc]


def to_dict(payload: Any) -> Dict[str, Any]:
    """把 Schema 实例（Pydantic 或 dataclass 回退）或 dict 转为 dict。"""
    if isinstance(payload, dict):
        return payload
    if hasattr(payload, "model_dump"):
        return payload.model_dump()
    if is_dataclass(payload):
        return asdict(payload)
    from app.core.errors import ApiError, ErrorCode

    raise ApiError(ErrorCode.INVALID_PARAM, "请求体格式不合法", 422)
