"""R-01 请求 Schema（Pydantic 优先，依赖缺失时 dataclass 回退）。

业务校验统一复用 app.services.auth_service.validate_*，本层不重复实现规则
（PROJECT_RULES.md 2.4 第 4 条）。to_dict 由 app.schemas.common 统一提供并在此
重导出，以兼容 R-01 既有调用方；统一响应信封见 app.schemas.common.Envelope。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from app.schemas.common import to_dict  # noqa: F401  (重导出，保持 R-01 调用方不变)

try:
    from pydantic import BaseModel, Field

    _HAS_PYDANTIC = True
except ImportError:
    _HAS_PYDANTIC = False


if _HAS_PYDANTIC:

    class RegisterRequest(BaseModel):
        account: str = Field(
            ..., min_length=3, max_length=64, description="登录账号，3-64 位"
        )
        password: str = Field(
            ..., min_length=8, max_length=128, description="登录口令，8-128 位"
        )
        display_name: str = Field(
            ..., min_length=1, max_length=32, description="展示姓名，1-32 位"
        )
        role: str = Field(
            default="student", description="角色：student/teacher/alumnus"
        )
        email: Optional[str] = Field(default=None, description="可选邮箱")
        grade: Optional[str] = Field(
            default=None, max_length=16, description="可选年级：大一/大二/大三/大四/研究生"
        )
        invite_code: Optional[str] = Field(
            default=None, max_length=64, description="教师注册邀请码（仅教师角色需要）"
        )

    class LoginRequest(BaseModel):
        account: str = Field(..., min_length=3, max_length=64, description="登录账号")
        password: str = Field(..., min_length=1, max_length=128, description="登录口令")

    class ChangePasswordRequest(BaseModel):
        old_password: str = Field(..., min_length=1, max_length=128, description="当前密码")
        new_password: str = Field(..., min_length=8, max_length=128, description="新密码，8-128 位含字母与数字")

    class ResetPasswordRequest(BaseModel):
        account: str = Field(..., min_length=3, max_length=64, description="待重置密码的学生账号")
        new_password: str = Field(..., min_length=8, max_length=128, description="新密码，8-128 位含字母与数字")

    class BatchImportRequest(BaseModel):
        students: List[Dict[str, Any]] = Field(
            ..., min_length=1, max_length=200, description="待批量导入的学生列表（单批最多 200 人）"
        )

else:

    @dataclass
    class RegisterRequest:  # type: ignore[no-redef]
        account: str
        password: str
        display_name: str
        role: str = "student"
        email: Optional[str] = None
        grade: Optional[str] = None
        invite_code: Optional[str] = None

    @dataclass
    class LoginRequest:  # type: ignore[no-redef]
        account: str
        password: str

    @dataclass
    class ChangePasswordRequest:  # type: ignore[no-redef]
        old_password: str
        new_password: str

    @dataclass
    class ResetPasswordRequest:  # type: ignore[no-redef]
        account: str
        new_password: str

    @dataclass
    class BatchImportRequest:  # type: ignore[no-redef]
        students: List[Dict[str, Any]] = field(default_factory=list)
