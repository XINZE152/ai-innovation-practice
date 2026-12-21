"""R-02 路由：框架无关 handler + FastAPI 适配层（D2-01）。

权限由 require() 依赖收口（3.3）；handler 可直接被业务层测试调用。
D3：Schema / Principal / Envelope 提升为模块顶层导入，供 OpenAPI 注解解析。
P0-4：新增 GET /api/v1/jobs 公共岗位池接口，打通跨角色岗位可见性。
"""
from __future__ import annotations

from typing import Any, Dict, Tuple

from app.api.auth import dispatch
from app.core.errors import success
from app.core.security import Permission, Principal, require
from app.schemas.common import Envelope, to_dict
from app.schemas.jobs import JobCreateRequest

Response = Tuple[int, Dict[str, Any]]


def create_job_handler(payload: Any, principal: Any, service: Any) -> Response:
    return 201, success(service.create(to_dict(payload), principal))


def mine_jobs_handler(principal: Any, service: Any) -> Response:
    return 200, success(service.mine(principal))


def list_jobs_handler(principal: Any, service: Any) -> Response:
    return 200, success(service.list_all(principal))


def attach_routes(app: Any, runtime: Any) -> None:
    """FastAPI 适配层：仅在依赖就绪时调用。"""
    from fastapi import APIRouter, Depends, Header
    from fastapi.responses import JSONResponse

    router = APIRouter(prefix="/api/v1/jobs", tags=["R-02 jobs"])
    create_dep = require(
        Permission.JOB_CREATE,
        runtime.tokens,
        runtime.settings.job_create_allowed_roles,
    )
    read_dep = require(Permission.JOB_READ_SELF, runtime.tokens)
    list_dep = require(Permission.JOB_READ_ALL, runtime.tokens)

    def current_user(
        authorization: str | None = Header(default=None, alias="Authorization")
    ) -> Principal:
        return create_dep(authorization)

    def reading_user(
        authorization: str | None = Header(default=None, alias="Authorization")
    ) -> Principal:
        return read_dep(authorization)

    def listing_user(
        authorization: str | None = Header(default=None, alias="Authorization")
    ) -> Principal:
        return list_dep(authorization)

    @router.post("", response_model=Envelope, status_code=201)
    def create_job(
        body: JobCreateRequest, principal: Principal = Depends(current_user)
    ):
        status, payload = dispatch(
            create_job_handler, body, principal, runtime.jobs
        )
        return JSONResponse(status_code=status, content=payload)

    @router.get("", response_model=Envelope)
    def list_jobs(principal: Principal = Depends(listing_user)):
        status, payload = dispatch(list_jobs_handler, principal, runtime.jobs)
        return JSONResponse(status_code=status, content=payload)

    @router.get("/mine", response_model=Envelope)
    def mine_jobs(principal: Principal = Depends(reading_user)):
        status, payload = dispatch(mine_jobs_handler, principal, runtime.jobs)
        return JSONResponse(status_code=status, content=payload)

    app.include_router(router)
