"""usage_event 导出路由（D5-01）：框架无关 handler + FastAPI 适配层。

权限由 require(Permission.USAGE_EXPORT, ..., allowed_roles) 收口（3.3）；
Schema / Principal / Envelope 全部模块顶层导入，避免 ForwardRef 未定义。
"""
from __future__ import annotations

from typing import Any, Dict, Tuple

from app.api.auth import dispatch
from app.core.errors import success
from app.core.security import Permission, Principal, require
from app.schemas.common import Envelope

Response = Tuple[int, Dict[str, Any]]


def export_usage_handler(principal: Any, service: Any) -> Response:
    return 200, success(service.export(principal))


def attach_routes(app: Any, runtime: Any) -> None:
    """FastAPI 适配层：仅在依赖就绪时调用。"""
    from fastapi import APIRouter, Depends, Header
    from fastapi.responses import JSONResponse

    router = APIRouter(prefix="/api/v1/usage", tags=["D5-05 usage"])
    export_dep = require(
        Permission.USAGE_EXPORT,
        runtime.tokens,
        runtime.settings.usage_export_allowed_roles,
    )

    def exporting_user(
        authorization: str | None = Header(default=None, alias="Authorization")
    ) -> Principal:
        return export_dep(authorization)

    @router.get("/export", response_model=Envelope)
    def export_usage(principal: Principal = Depends(exporting_user)):
        status, payload = dispatch(
            export_usage_handler, principal, runtime.usage_export
        )
        return JSONResponse(status_code=status, content=payload)

    app.include_router(router)
