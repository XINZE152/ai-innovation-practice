"""二/6 模拟面试路由（D3-01；P0-5 角色收窄；P1-2 历史面试列表）：框架无关 handler + FastAPI 适配层。

音频上传按 3.2.1 裁剪后四原则：录音前单独授权、音频不进审计、
临时文件限期删除、生产门禁 fail-closed；密钥不进代码/日志。
"""
from __future__ import annotations

from typing import Any, Dict, Tuple

from app.api.auth import dispatch
from app.core.errors import success
from app.core.security import Permission, Principal, require
from app.schemas.common import Envelope, to_dict
from app.schemas.interviews import AnswerRequest, InterviewCreateRequest

# UploadFile 需在模块 globals 中可解析，否则 FastAPI 生成 OpenAPI 时
# 字符串化的注解会变成未定义 ForwardRef；依赖缺失时回退 Any，handler 层仍可测。
try:
    from fastapi import UploadFile
except ImportError:  # pragma: no cover - 仅在 FastAPI 未安装时
    UploadFile = Any  # type: ignore[assignment,misc]

Response = Tuple[int, Dict[str, Any]]


def create_interview_handler(payload: Any, principal: Any, service: Any) -> Response:
    return 201, success(service.create(to_dict(payload), principal))


def list_interviews_handler(principal: Any, service: Any) -> Response:
    return 200, success(service.list_mine(principal))


def get_interview_handler(interview_id: Any, principal: Any, service: Any) -> Response:
    return 200, success(service.get(interview_id, principal))


def answer_handler(interview_id: Any, payload: Any, principal: Any,
                   service: Any) -> Response:
    return 200, success(
        service.answer(interview_id, to_dict(payload), principal)
    )


def upload_audio_handler(interview_id: Any, filename: Any, mime_type: Any,
                         audio_bytes: Any, consent: Any, principal: Any,
                         service: Any) -> Response:
    return 200, success(
        service.upload_audio(
            interview_id, filename, mime_type, audio_bytes, consent, principal
        )
    )


def attach_routes(app: Any, runtime: Any) -> None:
    from fastapi import APIRouter, Depends, File, Form, Header
    from fastapi.responses import JSONResponse

    router = APIRouter(prefix="/api/v1/interviews", tags=["D3-06 interviews"])
    allowed_roles = runtime.settings.student_feature_allowed_roles
    write_dep = require(Permission.INTERVIEW_WRITE_SELF, runtime.tokens, allowed_roles)
    read_dep = require(Permission.INTERVIEW_READ_SELF, runtime.tokens, allowed_roles)

    def current_user(
        authorization: str | None = Header(default=None, alias="Authorization")
    ) -> Principal:
        return write_dep(authorization)

    def reading_user(
        authorization: str | None = Header(default=None, alias="Authorization")
    ) -> Principal:
        return read_dep(authorization)

    @router.post("", response_model=Envelope, status_code=201)
    def create_interview(
        body: InterviewCreateRequest, principal: Principal = Depends(current_user)
    ):
        status, payload = dispatch(
            create_interview_handler, body, principal, runtime.interviews
        )
        return JSONResponse(status_code=status, content=payload)

    @router.get("/mine", response_model=Envelope)
    def list_my_interviews(principal: Principal = Depends(reading_user)):
        status, payload = dispatch(
            list_interviews_handler, principal, runtime.interviews
        )
        return JSONResponse(status_code=status, content=payload)

    @router.get("/{interview_id}", response_model=Envelope)
    def get_interview(
        interview_id: str, principal: Principal = Depends(reading_user)
    ):
        status, payload = dispatch(
            get_interview_handler, interview_id, principal, runtime.interviews
        )
        return JSONResponse(status_code=status, content=payload)

    @router.post("/{interview_id}/answers", response_model=Envelope)
    def answer(
        interview_id: str, body: AnswerRequest,
        principal: Principal = Depends(current_user),
    ):
        status, payload = dispatch(
            answer_handler, interview_id, body, principal, runtime.interviews
        )
        return JSONResponse(status_code=status, content=payload)

    @router.post("/{interview_id}/audio", response_model=Envelope)
    async def upload_audio(
        interview_id: str,
        audio: UploadFile = File(..., description="语音作答音频"),
        consent: bool = Form(..., description="录音前单独授权，必须为 true"),
        principal: Principal = Depends(current_user),
    ):
        audio_bytes = await audio.read()
        status, payload = dispatch(
            upload_audio_handler,
            interview_id,
            audio.filename or "",
            audio.content_type or "",
            audio_bytes,
            consent,
            principal,
            runtime.interviews,
        )
        return JSONResponse(status_code=status, content=payload)

    app.include_router(router)
