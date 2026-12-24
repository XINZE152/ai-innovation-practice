"""权限依赖骨架（PROJECT_RULES.md 3.3，第 241-248 行）。

- 角色只取需求文档出现的三类（学生/教师/校友）；管理员按 Q6 暂不设。
- 权限判断统一收口在 require()，路由层不逐接口手写判断。
- 本模块框架无关：FastAPI 适配层负责把返回的依赖函数绑定到 Header/Depends。
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Any, Callable, Optional


class Role(str, Enum):
    STUDENT = "student"
    TEACHER = "teacher"
    ALUMNUS = "alumnus"


class Permission(str, Enum):
    AUTH_REGISTER = "auth:register"
    AUTH_LOGIN = "auth:login"
    USER_READ_SELF = "user:read:self"
    # D2：R-02 / R-03
    JOB_CREATE = "job:create"
    JOB_READ_SELF = "job:read:self"
    JOB_READ_ALL = "job:read:all"
    SKILL_ANALYZE = "skill:analyze"
    # D3：二/4 自评、二/5 简历、二/6 语音面试
    PROFILE_WRITE_SELF = "profile:write:self"
    PROFILE_READ_SELF = "profile:read:self"
    RESUME_WRITE_SELF = "resume:write:self"
    RESUME_READ_SELF = "resume:read:self"
    INTERVIEW_WRITE_SELF = "interview:write:self"
    INTERVIEW_READ_SELF = "interview:read:self"
    # D4：二/7 推荐查询 / 定制简历 / 批量下载
    RECOMMEND_READ = "recommend:read"
    RECOMMEND_DOWNLOAD = "recommend:download"
    # D5：usage_event 导出（教师角色）
    USAGE_EXPORT = "usage:export"
    # P0/P1：账号密码管理与教师批量导入
    USER_CHANGE_PASSWORD = "user:change_password"
    TEACHER_RESET_PASSWORD = "teacher:reset_password"
    TEACHER_BATCH_IMPORT = "teacher:batch_import"


PUBLIC_PERMISSIONS = frozenset({Permission.AUTH_REGISTER, Permission.AUTH_LOGIN})


@dataclass(frozen=True)
class Principal:
    user_id: str
    role: Role
    expires_at: int
    anonymous: bool = False


ANONYMOUS_PRINCIPAL = Principal(
    user_id="", role=Role.STUDENT, expires_at=0, anonymous=True
)


def parse_bearer(authorization: Optional[str]) -> str:
    """从 Authorization 头提取令牌，失败抛统一 401。"""
    if not authorization or not authorization.strip():
        from app.core.errors import ApiError, ErrorCode

        raise ApiError(ErrorCode.UNAUTHORIZED, "缺少访问令牌", 401)
    parts = authorization.strip().split(" ", 1)
    if len(parts) != 2 or parts[0].lower() != "bearer" or not parts[1].strip():
        from app.core.errors import ApiError, ErrorCode

        raise ApiError(ErrorCode.UNAUTHORIZED, "令牌格式不正确", 401)
    return parts[1].strip()


def require(
    perm: Permission,
    token_service: Any,
    allowed_roles: Optional[Any] = None,
) -> Callable[..., Principal]:
    """返回权限依赖函数（3.3 权限收口）。

    perm 为公开权限时直接返回匿名 Principal；否则解析 Bearer 并校验令牌。
    allowed_roles 非空时额外校验角色，不在允许范围抛 403（供 Q6 收窄范围使用）。
    FastAPI 适配层用 Depends(require(...)) 挂载；框架无关 handler 直接调用。
    token_service 需提供 verify(token) -> Principal。
    """
    allowed = frozenset(str(r) for r in allowed_roles) if allowed_roles else None

    def _dependency(authorization: Optional[str] = None) -> Principal:
        if perm in PUBLIC_PERMISSIONS:
            return ANONYMOUS_PRINCIPAL
        token = parse_bearer(authorization)
        principal = token_service.verify(token)
        from app.core.logging_config import set_user_context

        set_user_context(principal.user_id, principal.role.value)
        if allowed is not None and principal.role.value not in allowed:
            from app.core.errors import ApiError, ErrorCode

            raise ApiError(ErrorCode.FORBIDDEN, "当前角色无此操作权限", 403)
        return principal

    _dependency.permission = perm  # type: ignore[attr-defined]
    return _dependency
