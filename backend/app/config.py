"""配置加载（fail-closed）。

敏感项从 .env / 环境变量读取；缺失、为空或仍为 YOUR_ 占位值时拒绝启动。
本文件不填任何真实值；.env 由项目负责人自行创建且已被 .gitignore 忽略。
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Mapping, Optional, Tuple
import os

_PLACEHOLDER_PREFIX = "YOUR_"
_REQUIRED_SENSITIVE = ("SESSION_SECRET", "LLM_API_KEY")
_ENV_KEYS = (
    "SESSION_SECRET",
    "LLM_API_KEY",
    "LLM_BASE_URL",
    "LLM_MODEL",
    "STT_API_KEY",
    "TTS_API_KEY",
    "APP_ENV",
    "TOKEN_TTL_SECONDS",
    "PBKDF2_ITERATIONS",
    "LOGIN_RATE_LIMIT",
    "LOGIN_RATE_WINDOW_SECONDS",
    "REGISTRATION_ALLOWED_ROLES",
    # D2：JSON 持久化路径、LLM Provider 模式、R-02 角色范围
    "USERS_FILE",
    "JOBS_FILE",
    "LLM_PROVIDER",
    "JOB_CREATE_ALLOWED_ROLES",
    # D3：技能自评 / 简历 / 面试数据文件、音频与 PDF 引擎配置
    "PROFILE_FILE",
    "RESUMES_FILE",
    "INTERVIEWS_FILE",
    "AUDIO_TEMP_DIR",
    "AUDIO_RETENTION_SECONDS",
    "VOICE_PROVIDER",
    "PDF_ENGINE",
    # D4：二/7 推荐与批量下载（均为非凭证开关 / 数据文件路径）
    "USAGE_EVENTS_FILE",
    "RECOMMEND_ALLOWED_ROLES",
    "RECOMMEND_DOWNLOAD_LIMIT",
    # D5：前端静态目录、usage_event 导出角色范围（均为非凭证）
    "FRONTEND_DIR",
    "USAGE_EXPORT_ALLOWED_ROLES",
    # P0/P1：教师注册邀请码与角色隔离配置
    "TEACHER_INVITE_CODE",
    "ALLOW_PUBLIC_TEACHER_REGISTRATION",
    "STUDENT_FEATURE_ALLOWED_ROLES",
)


class ConfigurationError(RuntimeError):
    """敏感配置缺失或仍为占位值。"""


@dataclass(frozen=True)
class Settings:
    session_secret: str
    llm_api_key: str
    llm_base_url: str = ""
    llm_model: str = ""
    stt_api_key: str = ""
    tts_api_key: str = ""
    app_env: str = "dev"
    # P1-5：放宽默认会话有效期至 8 小时，避免实测写简历或面试中途被 401 踢出
    token_ttl_seconds: int = 28800
    pbkdf2_iterations: int = 200_000
    login_rate_limit: int = 10
    login_rate_window_seconds: int = 60
    # 「每个师生」范围：T-02（Q6）未确认前为空元组 = 通用注册，不写死「仅限师生」
    registration_allowed_roles: Tuple[str, ...] = ()
    # P0-1：教师注册邀请码（非空时注册 teacher 必须匹配；为空且未开启公开注册则拒绝）
    teacher_invite_code: str = ""
    allow_public_teacher_registration: bool = False
    # P0-5：学生专属功能（自评/简历/面试）允许角色，默认仅 student，可配置为 student,teacher 便于演示
    student_feature_allowed_roles: Tuple[str, ...] = ("student",)
    # D2：JSON 文件持久化路径（相对路径以工作区根为基准）
    users_file: str = "backend/.data/users.json"
    jobs_file: str = "backend/.data/jobs.json"
    # D2：LLM Provider 模式，mock | real；本期默认 mock（凭证仍为 YOUR_ 占位）
    llm_provider: str = "mock"
    # D2：R-02 允许创建岗位的角色，空 = 学生/教师/校友三类均可（二/2）
    job_create_allowed_roles: Tuple[str, ...] = ()
    # D3：技能自评 / 简历 / 面试数据文件（同目录不同文件，复用 JsonKVStore）
    profile_file: str = "backend/.data/profile.json"
    resumes_file: str = "backend/.data/resumes.json"
    interviews_file: str = "backend/.data/interviews.json"
    # D3：音频临时目录与保留秒数（3.2.1 裁剪后「临时音频限期删除」）
    audio_temp_dir: str = "backend/.data/audio_tmp"
    audio_retention_seconds: int = 3600
    # D3：语音 Provider 模式 mock | real（本期默认 mock，真实凭证未填）
    voice_provider: str = "mock"
    # D3：PDF 导出引擎 playwright | weasyprint（决策记录 §8.2）
    pdf_engine: str = "playwright"
    # D4：批量下载留痕事件文件（usage_event，与 Q5 取证链不同用途、同一存储）
    usage_events_file: str = "backend/.data/usage_events.json"
    # D4：允许推荐/下载的角色；留空按 teacher 生效（企业下载方待 T-02 Q6 确认）
    recommend_allowed_roles: Tuple[str, ...] = ("teacher",)
    # D4：单个下载包人数上限（二/7 契约 §0.1 E_TOO_MANY_STUDENTS）
    recommend_download_limit: int = 50
    # D5：前端静态目录（相对工作区根；由 FastAPI StaticFiles 托管）
    frontend_dir: str = "frontend/static"
    # D5：允许导出 usage_event 的角色；留空按 teacher 生效（Q6 待确认）
    usage_export_allowed_roles: Tuple[str, ...] = ("teacher",)


def _as_roles(values: Mapping[str, str], key: str) -> Tuple[str, ...]:
    raw = values.get(key, "").strip()
    return tuple(
        item.strip() for item in raw.split(",") if item.strip()
    ) if raw else ()


def resolve_data_path(value: str) -> Path:
    """把配置中的相对路径解析为工作区根下的绝对路径。"""
    path = Path(value)
    return path if path.is_absolute() else Path(__file__).resolve().parents[2] / path


def _read_dotenv() -> Dict[str, str]:
    """按 backend/.env、根目录 .env 顺序读取，后者覆盖前者。纯标准库实现。"""
    root = Path(__file__).resolve().parents[2]
    values: Dict[str, str] = {}
    for path in (root / "backend" / ".env", root / ".env"):
        if not path.is_file():
            continue
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, value = line.partition("=")
            values[key.strip()] = value.strip().strip('"').strip("'")
    return values


def _as_int(values: Mapping[str, str], key: str, default: int) -> int:
    raw = values.get(key, "").strip()
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError as exc:
        raise ConfigurationError(f"配置项 {key} 必须为整数") from exc


def load_settings(env: Optional[Mapping[str, str]] = None) -> Settings:
    """加载配置。env 非 None 时以其为唯一来源（便于测试 fail-closed）。

    fail-closed：SESSION_SECRET、LLM_API_KEY 缺失 / 为空 / 仍为 YOUR_ 占位 → 抛异常。
    """
    if env is not None:
        merged: Dict[str, str] = {str(k): str(v) for k, v in env.items()}
    else:
        merged = _read_dotenv()
        for key in _ENV_KEYS:
            if key in os.environ:
                merged[key] = os.environ[key]

    for key in _REQUIRED_SENSITIVE:
        value = merged.get(key, "").strip()
        if not value or value.startswith(_PLACEHOLDER_PREFIX):
            raise ConfigurationError(
                f"敏感配置 {key} 缺失或仍为占位值，拒绝启动（fail-closed）"
            )

    provider = (merged.get("LLM_PROVIDER", "mock").strip().lower() or "mock")
    if provider not in ("mock", "real"):
        raise ConfigurationError("LLM_PROVIDER 仅支持 mock 或 real")
    voice_provider = (
        merged.get("VOICE_PROVIDER", "mock").strip().lower() or "mock"
    )
    if voice_provider not in ("mock", "real"):
        raise ConfigurationError("VOICE_PROVIDER 仅支持 mock 或 real")
    pdf_engine = merged.get("PDF_ENGINE", "playwright").strip().lower() or "playwright"
    if pdf_engine not in ("playwright", "weasyprint"):
        raise ConfigurationError("PDF_ENGINE 仅支持 playwright 或 weasyprint")

    return Settings(
        session_secret=merged["SESSION_SECRET"].strip(),
        llm_api_key=merged["LLM_API_KEY"].strip(),
        llm_base_url=merged.get("LLM_BASE_URL", "").strip(),
        llm_model=merged.get("LLM_MODEL", "").strip(),
        stt_api_key=merged.get("STT_API_KEY", "").strip(),
        tts_api_key=merged.get("TTS_API_KEY", "").strip(),
        app_env=merged.get("APP_ENV", "dev").strip() or "dev",
        token_ttl_seconds=_as_int(merged, "TOKEN_TTL_SECONDS", 28800),
        pbkdf2_iterations=_as_int(merged, "PBKDF2_ITERATIONS", 200_000),
        login_rate_limit=_as_int(merged, "LOGIN_RATE_LIMIT", 10),
        login_rate_window_seconds=_as_int(
            merged, "LOGIN_RATE_WINDOW_SECONDS", 60
        ),
        registration_allowed_roles=_as_roles(merged, "REGISTRATION_ALLOWED_ROLES"),
        teacher_invite_code=merged.get("TEACHER_INVITE_CODE", "").strip(),
        allow_public_teacher_registration=(
            merged.get("ALLOW_PUBLIC_TEACHER_REGISTRATION", "").strip().lower()
            in ("1", "true", "yes", "on")
        ),
        student_feature_allowed_roles=(
            _as_roles(merged, "STUDENT_FEATURE_ALLOWED_ROLES") or ("student",)
        ),
        users_file=merged.get("USERS_FILE", "backend/.data/users.json").strip()
        or "backend/.data/users.json",
        jobs_file=merged.get("JOBS_FILE", "backend/.data/jobs.json").strip()
        or "backend/.data/jobs.json",
        llm_provider=provider,
        job_create_allowed_roles=_as_roles(merged, "JOB_CREATE_ALLOWED_ROLES"),
        profile_file=merged.get("PROFILE_FILE", "backend/.data/profile.json").strip()
        or "backend/.data/profile.json",
        resumes_file=merged.get("RESUMES_FILE", "backend/.data/resumes.json").strip()
        or "backend/.data/resumes.json",
        interviews_file=merged.get("INTERVIEWS_FILE", "backend/.data/interviews.json").strip()
        or "backend/.data/interviews.json",
        audio_temp_dir=merged.get("AUDIO_TEMP_DIR", "backend/.data/audio_tmp").strip()
        or "backend/.data/audio_tmp",
        audio_retention_seconds=_as_int(merged, "AUDIO_RETENTION_SECONDS", 3600),
        voice_provider=voice_provider,
        pdf_engine=pdf_engine,
        usage_events_file=merged.get("USAGE_EVENTS_FILE", "backend/.data/usage_events.json").strip()
        or "backend/.data/usage_events.json",
        recommend_allowed_roles=(
            _as_roles(merged, "RECOMMEND_ALLOWED_ROLES") or ("teacher",)
        ),
        recommend_download_limit=_as_int(merged, "RECOMMEND_DOWNLOAD_LIMIT", 50),
        frontend_dir=merged.get("FRONTEND_DIR", "frontend/static").strip()
        or "frontend/static",
        usage_export_allowed_roles=(
            _as_roles(merged, "USAGE_EXPORT_ALLOWED_ROLES") or ("teacher",)
        ),
    )
