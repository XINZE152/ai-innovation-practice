"""前端错误日志上报 Schema（LOGGING-01）。

遵循项目规范：模块顶层定义 Pydantic 模型，缺失 Pydantic 时回退 dataclass；
业务级长度/枚举校验在 handler 层执行，保证统一信封与错误码。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

try:
    from pydantic import BaseModel, Field

    _HAS_PYDANTIC = True
except ImportError:
    _HAS_PYDANTIC = False


if _HAS_PYDANTIC:

    class ClientLogRequest(BaseModel):
        level: str = Field(default="error", description="日志级别：error / warn / info")
        event: str = Field(..., description="事件类型，如 js_error / unhandled_rejection / api_error")
        message: str = Field(..., description="错误摘要（不含密码、令牌等敏感信息）")
        page: str = Field(..., description="发生错误的页面路径，如 /resume.html")
        source: Optional[str] = Field(default=None, description="报错脚本或接口路径")
        line: Optional[int] = Field(default=None, description="脚本行号")
        col: Optional[int] = Field(default=None, description="脚本列号")
        stack: Optional[str] = Field(default=None, description="截断后的调用堆栈")
        client_trace_id: Optional[str] = Field(
            default=None, description="关联的后端 API trace_id（如有）"
        )

else:

    @dataclass
    class ClientLogRequest:  # type: ignore[no-redef]
        event: str
        message: str
        page: str
        level: str = "error"
        source: Optional[str] = None
        line: Optional[int] = None
        col: Optional[int] = None
        stack: Optional[str] = None
        client_trace_id: Optional[str] = None
