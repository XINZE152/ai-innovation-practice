"""应用工厂与启动入口（FastAPI 定案，见 docs/决策记录.md §6）。

create_app() 只在 FastAPI 可用时调用；业务层（app/core、app/services）与
app/api 的 handler 不依赖第三方库，因此测试可在依赖缺失时真实运行。
D2：build_runtime 返回 Runtime 容器，挂载 R-01 / R-02 / R-03 三组路由。
D3：追加二/4 自评、二/5 简历、二/6 语音面试三组路由。
D4：追加二/7 推荐 / 定制简历 / 批量下载一组路由（3 条路径）。
D5：追加 usage_event 导出（1 条路径，共 19 条）；挂载前端静态资源。
D6：Q5 三事件埋点接入业务节点（register / resume_created / interview_completed），
    补齐 P3 前端页面 resume.html / interview.html；接口数量不变（仍 19 条）。
D7：/docs 改为**本地自托管 Swagger UI**（jsdelivr 在部分网络不可达会导致白屏），
    并补 /favicon.ico；两条路由 include_in_schema=False，接口数量仍 19 条。
"""
from __future__ import annotations

import logging
import time
from typing import Optional
import uuid

from app.config import Settings, load_settings, resolve_data_path
from app.core.errors import ApiError, ErrorCode
from app.core.logging_config import (
    bind_request_context,
    configure_logging,
    is_valid_trace_id,
    reset_request_context,
)
from app.services.runtime import Runtime, build_runtime as _build_runtime

logger = logging.getLogger("app.main")
http_logger = logging.getLogger("app.http")

APP_TITLE = "AI 赋能职业发展和面试指导产品 API"
APP_VERSION = "0.7.0"

# /docs 使用的本地静态资源（随仓库分发，离线可用；见 frontend/static/vendor/swagger-ui/）
DOCS_JS_URL = "/static/vendor/swagger-ui/swagger-ui-bundle.js"
DOCS_CSS_URL = "/static/vendor/swagger-ui/swagger-ui.css"
FAVICON_URL = "/static/favicon.svg"


def build_runtime(settings: Optional[Settings] = None) -> Runtime:
    """构造运行时容器。settings 为 None 时执行 fail-closed 校验。"""
    resolved = settings if settings is not None else load_settings()
    return _build_runtime(resolved)


def create_app(settings: Optional[Settings] = None):
    """FastAPI 应用工厂。依赖缺失时给出清晰错误，不静默降级。"""
    try:
        from fastapi import FastAPI
        from fastapi.responses import JSONResponse
    except ImportError as exc:
        raise RuntimeError(
            "FastAPI 未安装：请先安装 backend/requirements.txt 中的依赖"
        ) from exc

    from app.api.auth import attach_routes as attach_auth
    from app.api.interviews import attach_routes as attach_interviews
    from app.api.jobs import attach_routes as attach_jobs
    from app.api.logs import attach_routes as attach_logs
    from app.api.profile import attach_routes as attach_profile
    from app.api.recommendations import attach_routes as attach_recommendations
    from app.api.resumes import attach_routes as attach_resumes
    from app.api.skills import attach_routes as attach_skills
    from app.api.usage import attach_routes as attach_usage

    runtime = build_runtime(settings)
    configure_logging(runtime.settings)
    logger.info(
        "app.startup",
        extra={
            "fields": {
                "app_env": runtime.settings.app_env,
                "llm_provider": runtime.settings.llm_provider,
                "voice_provider": runtime.settings.voice_provider,
                "log_level": runtime.settings.log_level,
                "log_to_file": runtime.settings.log_to_file,
                "slow_query_ms": runtime.settings.log_slow_query_ms,
            }
        },
    )
    # docs_url/redoc_url 置 None：改用下方自托管版本，避免默认 CDN 依赖
    app = FastAPI(title=APP_TITLE, version=APP_VERSION, docs_url=None, redoc_url=None)

    @app.middleware("http")
    async def access_log_middleware(request, call_next):
        incoming_trace = request.headers.get("x-trace-id", "").strip()
        trace_id = incoming_trace if is_valid_trace_id(incoming_trace) else uuid.uuid4().hex
        forwarded = request.headers.get("x-forwarded-for", "")
        client_ip = (
            forwarded.split(",", 1)[0].strip()
            if forwarded
            else str(getattr(request.client, "host", "") or "unknown")
        )
        ctx_tokens = bind_request_context(trace_id, client_ip)
        start = time.perf_counter()
        path = request.url.path
        method = request.method
        user_agent = (request.headers.get("user-agent") or "")[:128]
        is_static = path.startswith("/static/") or path == "/favicon.ico"
        try:
            try:
                response = await call_next(request)
            except Exception:  # noqa: BLE001
                elapsed_ms = round((time.perf_counter() - start) * 1000, 2)
                http_logger.exception(
                    "http.unhandled_exception %s %s",
                    method,
                    path,
                    extra={
                        "fields": {
                            "method": method,
                            "path": path,
                            "status_code": 500,
                            "duration_ms": elapsed_ms,
                            "user_agent": user_agent,
                        }
                    },
                )
                err = ApiError(
                    ErrorCode.INTERNAL_ERROR,
                    "服务器内部错误，请稍后重试或联系管理员",
                    500,
                    trace_id=trace_id,
                )
                response = JSONResponse(status_code=500, content=err.to_response())
                response.headers["X-Trace-Id"] = trace_id
                return response

            elapsed_ms = round((time.perf_counter() - start) * 1000, 2)
            response.headers["X-Trace-Id"] = trace_id
            status_code = response.status_code
            fields = {
                "method": method,
                "path": path,
                "status_code": status_code,
                "duration_ms": elapsed_ms,
                "user_agent": user_agent,
            }
            if is_static and status_code < 400:
                http_logger.debug("http.static %s %s -> %d", method, path, status_code, extra={"fields": fields})
            elif status_code >= 500:
                http_logger.error("http.request %s %s -> %d", method, path, status_code, extra={"fields": fields})
            elif status_code >= 400:
                http_logger.warning("http.request %s %s -> %d", method, path, status_code, extra={"fields": fields})
            else:
                http_logger.info("http.request %s %s -> %d", method, path, status_code, extra={"fields": fields})
            return response
        finally:
            reset_request_context(ctx_tokens)

    @app.exception_handler(ApiError)
    async def api_error_handler(request, exc: ApiError):
        fields = {
            "method": request.method,
            "path": request.url.path,
            "error_code": exc.code.value,
            "http_status": exc.http_status,
        }
        if exc.http_status >= 500:
            http_logger.error("http.api_error %s", exc.code.value, extra={"fields": fields})
        elif exc.http_status in (401, 403, 429):
            http_logger.warning("http.api_error %s", exc.code.value, extra={"fields": fields})
        else:
            http_logger.info("http.api_error %s", exc.code.value, extra={"fields": fields})
        return JSONResponse(status_code=exc.http_status, content=exc.to_response())

    # D4：框架级入参校验失败（Pydantic）也统一为 {code,message,trace_id,data}，
    # 保证 docs/api/ 契约「错误响应同构」；2.1.1 要求的 E_INVALID_PARAM 不被
    # FastAPI 原生 {"detail": ...} 取代。业务级校验仍在各 service 的 _validate_*。
    try:
        from fastapi.exceptions import RequestValidationError

        @app.exception_handler(RequestValidationError)
        async def validation_error_handler(request, exc: RequestValidationError):
            locs = [
                ".".join(str(part) for part in item.get("loc", ()))
                for item in exc.errors()[:5]
            ]
            http_logger.warning(
                "http.validation_error",
                extra={
                    "fields": {
                        "method": request.method,
                        "path": request.url.path,
                        "error_locs": ",".join(locs),
                    }
                },
            )
            err = ApiError(ErrorCode.INVALID_PARAM, "请求参数校验不通过", 422)
            return JSONResponse(status_code=422, content=err.to_response())
    except ImportError:  # pragma: no cover - FastAPI 可用时才走到这里
        pass

    # D5：/api/v1/* 路由先注册；静态挂载放最后，保证 API 优先于静态托管。
    attach_auth(app, runtime)
    attach_jobs(app, runtime)
    attach_skills(app, runtime)
    attach_profile(app, runtime)
    attach_resumes(app, runtime)
    attach_interviews(app, runtime)
    attach_recommendations(app, runtime)
    attach_usage(app, runtime)
    attach_logs(app, runtime)

    _attach_docs(app, runtime.settings)
    _attach_frontend(app, runtime.settings)
    return app


def _attach_docs(app, settings: Settings) -> None:
    """D7：离线可用的接口文档页（替代 FastAPI 默认 /docs 的 CDN 依赖）。

    背景：默认 `get_swagger_ui_html()` 从 cdn.jsdelivr.net 加载 JS/CSS；该域名在
    部分网络（含本项目取证机）不可达，页面会整页空白。改为引用仓内的
    `frontend/static/vendor/swagger-ui/`，离线也能打开、`/openapi.json` 仍可机读。

    - 两条路由均 `include_in_schema=False`，`create_app().openapi()` 仍为 19 条路径；
    - 资源缺失时（如仅部署后端）返回一份极简说明页，不静默 500。
    """
    from pathlib import Path

    from fastapi.openapi.docs import get_swagger_ui_html
    from fastapi.responses import HTMLResponse, RedirectResponse

    frontend_dir = resolve_data_path(settings.frontend_dir)
    vendor = Path(frontend_dir) / "vendor" / "swagger-ui"
    vendor_ready = (vendor / "swagger-ui-bundle.js").is_file() and (
        vendor / "swagger-ui.css"
    ).is_file()

    @app.get("/docs", include_in_schema=False)
    async def api_docs():
        if vendor_ready:
            return get_swagger_ui_html(
                openapi_url=app.openapi_url or "/openapi.json",
                title=APP_TITLE + " · 接口文档",
                swagger_js_url=DOCS_JS_URL,
                swagger_css_url=DOCS_CSS_URL,
                swagger_favicon_url=FAVICON_URL,
            )
        return HTMLResponse(
            "<!DOCTYPE html><html lang='zh-CN'><head><meta charset='utf-8'>"
            "<title>接口文档（离线说明）</title></head><body>"
            "<h1>接口文档</h1>"
            "<p>Swagger UI 静态资源缺失（<code>frontend/static/vendor/swagger-ui/</code>），"
            "本页降级为说明页。</p>"
            "<p>机器可读的 OpenAPI 描述：<a href='/openapi.json'>/openapi.json</a></p>"
            "<p>补回资源：从 <code>swagger-ui-dist</code> 复制 "
            "<code>swagger-ui-bundle.js</code> 与 <code>swagger-ui.css</code> 即可。</p>"
            "</body></html>",
            status_code=200,
        )

    @app.get("/favicon.ico", include_in_schema=False)
    async def favicon():
        # 浏览器默认会请求 /favicon.ico；重定向到仓内 SVG，避免日志里持续 404
        return RedirectResponse(FAVICON_URL, status_code=307)


def _attach_frontend(app, settings: Settings) -> None:
    """D5：挂载前端静态资源（前端技术栈定案见 docs/决策记录.md §10）。

    - `/static` → frontend/static/（提供 /static/js/api.js、/static/css/app.css）
    - `/` → frontend/static/（html=True 提供首页与各 .html 页面）
    - 两者都在 /api/v1/* 路由之后注册，FastAPI 按注册顺序匹配，API 优先。
    - 目录不存在时不静默降级：跳过静态托管并由 API 继续服务（缺省形态），
      部署清单要求上线前确认 FRONTEND_DIR 存在（docs/部署清单.md）。
    """
    from fastapi.staticfiles import StaticFiles

    frontend_dir = resolve_data_path(settings.frontend_dir)
    if not frontend_dir.is_dir():
        # 面向纯后端/单测环境：目录未就绪时不挂载，但绝不写死密钥或造假页面
        import logging

        logging.getLogger("app.main").warning("frontend_dir_missing")
        return
    # 前缀挂载在前（更具体），根挂载兜底；API 路由早于两者注册
    app.mount("/static", StaticFiles(directory=str(frontend_dir)), name="static")
    app.mount("/", StaticFiles(directory=str(frontend_dir), html=True), name="frontend")


def main() -> None:
    """启动入口：先做 fail-closed 配置校验，再交给 uvicorn。"""
    settings = load_settings()
    import uvicorn

    uvicorn.run(create_app(settings), host="127.0.0.1", port=8000)


if __name__ == "__main__":
    main()
