"""二/5 AI 简历路由（D3-01；P0-5 角色收窄；P1-2 我的简历列表）：框架无关 handler + FastAPI 适配层。"""
from __future__ import annotations

from typing import Any, Dict, Tuple

from app.api.auth import dispatch
from app.core.errors import success
from app.core.security import Permission, Principal, require
from app.schemas.common import Envelope, to_dict
from app.schemas.resumes import ResumeCreateRequest
from app.services.resume_extract import extract_resume_text

try:
    from fastapi import UploadFile
except ImportError:  # pragma: no cover
    UploadFile = Any  # type: ignore[assignment,misc]

Response = Tuple[int, Dict[str, Any]]


def create_resume_handler(payload: Any, principal: Any, service: Any) -> Response:
    return 201, success(service.create(to_dict(payload), principal))


def list_resumes_handler(principal: Any, service: Any) -> Response:
    return 200, success(service.list_mine(principal))


def update_resume_handler(resume_id: Any, payload: Any, principal: Any,
                          service: Any) -> Response:
    return 200, success(service.update(resume_id, to_dict(payload), principal))


def get_resume_handler(resume_id: Any, principal: Any, service: Any) -> Response:
    return 200, success(service.get(resume_id, principal))


def render_resume_handler(resume_id: Any, principal: Any, service: Any) -> Response:
    return 200, success(service.render_html(resume_id, principal))


def export_pdf_handler(resume_id: Any, principal: Any, service: Any) -> Response:
    return 200, success(service.export_pdf(resume_id, principal))


def extract_text_handler(filename: str, raw: bytes, principal: Any) -> Response:
    if principal is None or principal.anonymous or not principal.user_id:
        from app.core.errors import ApiError, ErrorCode
        raise ApiError(ErrorCode.UNAUTHORIZED, "需要登录", 401)
    return 200, success(extract_resume_text(filename, raw))


def attach_routes(app: Any, runtime: Any) -> None:
    from fastapi import APIRouter, Depends, File, Header
    from fastapi.responses import JSONResponse

    router = APIRouter(prefix="/api/v1/resumes", tags=["D3-05 resumes"])
    allowed_roles = runtime.settings.student_feature_allowed_roles
    write_dep = require(Permission.RESUME_WRITE_SELF, runtime.tokens, allowed_roles)
    read_dep = require(Permission.RESUME_READ_SELF, runtime.tokens, allowed_roles)

    def current_user(
        authorization: str | None = Header(default=None, alias="Authorization")
    ) -> Principal:
        return write_dep(authorization)

    def reading_user(
        authorization: str | None = Header(default=None, alias="Authorization")
    ) -> Principal:
        return read_dep(authorization)

    @router.post("", response_model=Envelope, status_code=201)
    def create_resume(
        body: ResumeCreateRequest, principal: Principal = Depends(current_user)
    ):
        status, payload = dispatch(
            create_resume_handler, body, principal, runtime.resumes
        )
        return JSONResponse(status_code=status, content=payload)

    @router.post("/extract-text", response_model=Envelope)
    async def extract_resume_file_text(
        file: UploadFile = File(...),
        principal: Principal = Depends(current_user),
    ):
        raw = await file.read()
        status, payload = dispatch(
            extract_text_handler, file.filename or "resume", raw, principal
        )
        return JSONResponse(status_code=status, content=payload)

    @router.get("/mine", response_model=Envelope)
    def list_my_resumes(principal: Principal = Depends(reading_user)):
        status, payload = dispatch(
            list_resumes_handler, principal, runtime.resumes
        )
        return JSONResponse(status_code=status, content=payload)

    @router.put("/{resume_id}", response_model=Envelope)
    def update_resume(
        resume_id: str, body: ResumeCreateRequest,
        principal: Principal = Depends(current_user),
    ):
        status, payload = dispatch(
            update_resume_handler, resume_id, body, principal, runtime.resumes
        )
        return JSONResponse(status_code=status, content=payload)

    @router.get("/{resume_id}", response_model=Envelope)
    def get_resume(resume_id: str, principal: Principal = Depends(reading_user)):
        status, payload = dispatch(
            get_resume_handler, resume_id, principal, runtime.resumes
        )
        return JSONResponse(status_code=status, content=payload)

    @router.get("/{resume_id}/html", response_model=Envelope)
    def render_resume(resume_id: str, principal: Principal = Depends(reading_user)):
        status, payload = dispatch(
            render_resume_handler, resume_id, principal, runtime.resumes
        )
        return JSONResponse(status_code=status, content=payload)

    @router.post("/{resume_id}/pdf", response_model=Envelope)
    def export_pdf(resume_id: str, principal: Principal = Depends(reading_user)):
        status, payload = dispatch(
            export_pdf_handler, resume_id, principal, runtime.resumes
        )
        return JSONResponse(status_code=status, content=payload)

    app.include_router(router)
