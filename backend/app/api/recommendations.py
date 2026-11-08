"""二/7 路由：框架无关 handler + FastAPI 适配层（D4-01）。

权限由 require() 依赖收口（3.3），recommend_allowed_roles 默认 teacher；
handler 可直接被业务层测试调用。Schema / Principal / Envelope 全部模块顶层
导入，避免 D3 出现过的 ForwardRef 未定义（from __future__ import annotations）。
"""
from __future__ import annotations

from typing import Any, Dict, Tuple

from app.api.auth import dispatch
from app.core.errors import success
from app.core.security import Permission, Principal, require
from app.schemas.common import Envelope, to_dict
from app.schemas.recommendations import (
    BatchDownloadRequest,
    CustomResumeRequest,
    RecommendQueryRequest,
)

Response = Tuple[int, Dict[str, Any]]


def query_handler(payload: Any, principal: Any, service: Any) -> Response:
    return 200, success(service.query(to_dict(payload), principal))


def custom_resume_handler(payload: Any, principal: Any, service: Any) -> Response:
    return 200, success(service.custom_resume(to_dict(payload), principal))


def download_handler(payload: Any, principal: Any, service: Any) -> Response:
    return 200, success(service.download(to_dict(payload), principal))


def attach_routes(app: Any, runtime: Any) -> None:
    """FastAPI 适配层：仅在依赖就绪时调用。"""
    from fastapi import APIRouter, Depends, Header
    from fastapi.responses import JSONResponse

    router = APIRouter(prefix="/api/v1/recommendations", tags=["D4-07 recommendations"])
    read_dep = require(
        Permission.RECOMMEND_READ,
        runtime.tokens,
        runtime.settings.recommend_allowed_roles,
    )
    download_dep = require(
        Permission.RECOMMEND_DOWNLOAD,
        runtime.tokens,
        runtime.settings.recommend_allowed_roles,
    )

    def reading_user(
        authorization: str | None = Header(default=None, alias="Authorization")
    ) -> Principal:
        return read_dep(authorization)

    def downloading_user(
        authorization: str | None = Header(default=None, alias="Authorization")
    ) -> Principal:
        return download_dep(authorization)

    @router.post("/query", response_model=Envelope)
    def query(
        body: RecommendQueryRequest, principal: Principal = Depends(reading_user)
    ):
        status, payload = dispatch(
            query_handler, body, principal, runtime.recommendations
        )
        return JSONResponse(status_code=status, content=payload)

    @router.post("/custom-resume", response_model=Envelope)
    def custom_resume(
        body: CustomResumeRequest, principal: Principal = Depends(reading_user)
    ):
        status, payload = dispatch(
            custom_resume_handler, body, principal, runtime.recommendations
        )
        return JSONResponse(status_code=status, content=payload)

    @router.post("/download", response_model=Envelope)
    def download(
        body: BatchDownloadRequest, principal: Principal = Depends(downloading_user)
    ):
        status, payload = dispatch(
            download_handler, body, principal, runtime.recommendations
        )
        return JSONResponse(status_code=status, content=payload)

    app.include_router(router)
