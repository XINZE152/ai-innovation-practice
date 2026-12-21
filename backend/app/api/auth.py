"""R-01 路由：框架无关 handler + FastAPI 适配层。

handler 不依赖 FastAPI，便于在第三方依赖缺失时验证（决策记录 §6.2）；
attach_routes() 在 FastAPI 可用时挂载路由，并用 Depends(require(...))
把权限校验收口到依赖（3.3），路由函数不逐接口手写判断。
D2：参数由 AuthService 改为 Runtime 容器，统一响应信封复用 app.schemas.common。
D3：Schema / Principal / Envelope 提升为模块顶层导入 —— `from __future__ import
annotations` 下函数注解以字符串保存，FastAPI 生成 OpenAPI 时需在模块 globals
中解析这些名字；放在 attach_routes 局部会导致 ForwardRef 未定义（真实运行时暴露）。
P1：新增改密、教师重置学生密码与教师批量导入学生接口。
"""
from __future__ import annotations

import logging
from typing import Any, Callable, Dict, Optional, Tuple

from app.core.errors import ApiError, ErrorCode, success
from app.core.security import Permission, Principal, require
from app.schemas.auth import (
    BatchImportRequest,
    ChangePasswordRequest,
    LoginRequest,
    RegisterRequest,
    ResetPasswordRequest,
)
from app.schemas.common import Envelope, to_dict

logger = logging.getLogger("app.api.auth")

Response = Tuple[int, Dict[str, Any]]


def dispatch(handler: Callable[..., Response], *args: Any) -> Response:
    """统一执行 handler：业务异常转错误信封，未预期异常转 500 且不泄露细节。"""
    try:
        return handler(*args)
    except ApiError as exc:
        return exc.http_status, exc.to_response()
    except Exception:  # 不记录异常对象，避免堆栈里出现密码或令牌
        logger.error("api.internal_error")
        err = ApiError(ErrorCode.INTERNAL_ERROR, "服务内部错误，请稍后重试", 500)
        return err.http_status, err.to_response()


def register_handler(payload: Any, service: Any) -> Response:
    return 201, success(service.register(to_dict(payload)))


def login_handler(payload: Any, service: Any) -> Response:
    return 200, success(service.login(to_dict(payload)))


def me_handler(principal: Any, service: Any) -> Response:
    return 200, success(service.me(principal))


def change_password_handler(payload: Any, principal: Any, service: Any) -> Response:
    return 200, success(service.change_password(to_dict(payload), principal))


def reset_password_handler(payload: Any, principal: Any, service: Any) -> Response:
    return 200, success(service.reset_student_password(to_dict(payload), principal))


def batch_import_handler(payload: Any, principal: Any, service: Any) -> Response:
    return 200, success(service.batch_import_students(to_dict(payload), principal))


def attach_routes(app: Any, runtime: Any) -> None:
    """FastAPI 适配层：仅在依赖就绪时调用。"""
    from fastapi import APIRouter, Depends, Header
    from fastapi.responses import JSONResponse

    router = APIRouter(prefix="/api/v1/auth", tags=["R-01 auth"])
    auth_dependency = require(Permission.USER_READ_SELF, runtime.tokens)
    change_pwd_dep = require(Permission.USER_CHANGE_PASSWORD, runtime.tokens)
    reset_pwd_dep = require(
        Permission.TEACHER_RESET_PASSWORD, runtime.tokens, ("teacher",)
    )
    batch_import_dep = require(
        Permission.TEACHER_BATCH_IMPORT, runtime.tokens, ("teacher",)
    )

    def current_user(
        authorization: Optional[str] = Header(default=None, alias="Authorization")
    ) -> Principal:
        return auth_dependency(authorization)

    def changing_user(
        authorization: Optional[str] = Header(default=None, alias="Authorization")
    ) -> Principal:
        return change_pwd_dep(authorization)

    def resetting_teacher(
        authorization: Optional[str] = Header(default=None, alias="Authorization")
    ) -> Principal:
        return reset_pwd_dep(authorization)

    def importing_teacher(
        authorization: Optional[str] = Header(default=None, alias="Authorization")
    ) -> Principal:
        return batch_import_dep(authorization)

    @router.post("/register", response_model=Envelope, status_code=201)
    def register(body: RegisterRequest):
        status, payload = dispatch(register_handler, body, runtime.auth)
        return JSONResponse(status_code=status, content=payload)

    @router.post("/login", response_model=Envelope)
    def login(body: LoginRequest):
        status, payload = dispatch(login_handler, body, runtime.auth)
        return JSONResponse(status_code=status, content=payload)

    @router.get("/me", response_model=Envelope)
    def me(principal: Principal = Depends(current_user)):
        status, payload = dispatch(me_handler, principal, runtime.auth)
        return JSONResponse(status_code=status, content=payload)

    @router.post("/change-password", response_model=Envelope)
    def change_password(
        body: ChangePasswordRequest, principal: Principal = Depends(changing_user)
    ):
        status, payload = dispatch(
            change_password_handler, body, principal, runtime.auth
        )
        return JSONResponse(status_code=status, content=payload)

    @router.post("/reset-password", response_model=Envelope)
    def reset_password(
        body: ResetPasswordRequest, principal: Principal = Depends(resetting_teacher)
    ):
        status, payload = dispatch(
            reset_password_handler, body, principal, runtime.auth
        )
        return JSONResponse(status_code=status, content=payload)

    @router.post("/batch-import", response_model=Envelope)
    def batch_import(
        body: BatchImportRequest, principal: Principal = Depends(importing_teacher)
    ):
        status, payload = dispatch(
            batch_import_handler, body, principal, runtime.auth
        )
        return JSONResponse(status_code=status, content=payload)

    app.include_router(router)
