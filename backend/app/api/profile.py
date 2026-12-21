"""二/4 技能自评路由（D3-01）：框架无关 handler + FastAPI 适配层。"""
from __future__ import annotations

from typing import Any, Dict, Tuple

from app.api.auth import dispatch
from app.core.errors import success
from app.core.security import Permission, Principal, require
from app.schemas.common import Envelope, to_dict
from app.schemas.profile import ProfileUpdateRequest

Response = Tuple[int, Dict[str, Any]]


def put_profile_handler(payload: Any, principal: Any, service: Any) -> Response:
    return 200, success(service.put(to_dict(payload), principal))


def get_profile_handler(principal: Any, service: Any) -> Response:
    return 200, success(service.get(principal))


def attach_routes(app: Any, runtime: Any) -> None:
    from fastapi import APIRouter, Depends, Header
    from fastapi.responses import JSONResponse

    router = APIRouter(prefix="/api/v1/profile", tags=["D3-04 profile"])
    allowed_roles = runtime.settings.student_feature_allowed_roles
    write_dep = require(Permission.PROFILE_WRITE_SELF, runtime.tokens, allowed_roles)
    read_dep = require(Permission.PROFILE_READ_SELF, runtime.tokens, allowed_roles)

    def current_user(
        authorization: str | None = Header(default=None, alias="Authorization")
    ) -> Principal:
        return write_dep(authorization)

    def reading_user(
        authorization: str | None = Header(default=None, alias="Authorization")
    ) -> Principal:
        return read_dep(authorization)

    @router.put("/skills", response_model=Envelope)
    def put_skills(
        body: ProfileUpdateRequest, principal: Principal = Depends(current_user)
    ):
        status, payload = dispatch(
            put_profile_handler, body, principal, runtime.profile
        )
        return JSONResponse(status_code=status, content=payload)

    @router.get("/skills", response_model=Envelope)
    def get_skills(principal: Principal = Depends(reading_user)):
        status, payload = dispatch(get_profile_handler, principal, runtime.profile)
        return JSONResponse(status_code=status, content=payload)

    app.include_router(router)
