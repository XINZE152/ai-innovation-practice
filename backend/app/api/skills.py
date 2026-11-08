"""R-03 路由：框架无关 handler + FastAPI 适配层（D2-01）。

D3：Schema / Principal / Envelope 提升为模块顶层导入，供 OpenAPI 注解解析。
"""
from __future__ import annotations

from typing import Any, Dict, Tuple

from app.api.auth import dispatch
from app.core.errors import success
from app.core.security import Permission, Principal, require
from app.schemas.common import Envelope, to_dict
from app.schemas.skills import SkillAnalyzeRequest

Response = Tuple[int, Dict[str, Any]]


def analyze_skills_handler(payload: Any, principal: Any, service: Any) -> Response:
    return 200, success(service.analyze(to_dict(payload), principal))


def attach_routes(app: Any, runtime: Any) -> None:
    """FastAPI 适配层：仅在依赖就绪时调用。"""
    from fastapi import APIRouter, Depends, Header
    from fastapi.responses import JSONResponse

    router = APIRouter(prefix="/api/v1/skills", tags=["R-03 skills"])
    dep = require(Permission.SKILL_ANALYZE, runtime.tokens)

    def current_user(
        authorization: str | None = Header(default=None, alias="Authorization")
    ) -> Principal:
        return dep(authorization)

    @router.post("/analyze", response_model=Envelope)
    def analyze_skills(
        body: SkillAnalyzeRequest, principal: Principal = Depends(current_user)
    ):
        status, payload = dispatch(
            analyze_skills_handler, body, principal, runtime.skills
        )
        return JSONResponse(status_code=status, content=payload)

    app.include_router(router)
