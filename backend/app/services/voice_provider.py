"""二/6 语音 Provider 抽象（D3-01）。

按 `PROJECT_RULES.md` 3.2.1 经 **Q9 裁剪后适用**：
- 保留四条通用原则：① 密钥不进代码/日志；② 音频不进审计（只记元数据）；
  ③ 临时音频限期删除；④ 生产门禁（provider != mock 才允许生产启用）。
- **裁掉** `GatewayCallRecord`、`GenerationAuditEvent`、`payload_summary`、
  `result_payload`、`result_ref`、`ai_voice_audio_retention_hours`、
  `_validate_ai_feature_gates` 等另一仓库实体。

本期 ASR / TTS / LLM 全部走 Mock，不调用外部服务、不引入新的第三方服务
（因此 6.1 第 320 行「第三方服务引入」不触发，见 docs/决策记录.md §8.4）。
"""
from __future__ import annotations

import logging
import os
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Optional

from app.config import Settings, resolve_data_path
from app.core.errors import ApiError, ErrorCode

logger = logging.getLogger("app.voice")

# 音频不进审计：允许记录的元数据白名单（绝不含音频原文、转写文本、URL、密钥）
AUDIT_METADATA_KEYS = ("provider", "model", "duration_ms", "error_code",
                       "bytes", "mime_type", "created_at")
MAX_AUDIO_BYTES = 5 * 1024 * 1024  # 5 MiB，防止 DoS（3.1 长度/范围校验）
ALLOWED_AUDIO_SUFFIXES = (".wav", ".webm", ".mp3", ".m4a", ".ogg")
ALLOWED_MIME_TYPES = (
    "audio/wav", "audio/webm", "audio/mpeg", "audio/mp4", "audio/ogg",
    "application/octet-stream",
)


class VoiceProviderUnavailable(RuntimeError):
    """语音 Provider 不可用，应由上层切 Mock 或返回明确错误。"""


@dataclass(frozen=True)
class TranscriptionResult:
    transcript: str
    provider: str
    degraded: bool
    duration_ms: int


class ASRProvider(ABC):
    name = "base"

    @abstractmethod
    def available(self) -> bool: ...

    @abstractmethod
    def transcribe(self, audio_bytes: bytes, mime_type: str) -> TranscriptionResult: ...


class TTSProvider(ABC):
    name = "base"

    @abstractmethod
    def available(self) -> bool: ...

    @abstractmethod
    def synthesize(self, text: str) -> bytes: ...


class MockASRProvider(ASRProvider):
    """离线兜底：不解析音频内容，返回可预期的占位转写文本。"""

    name = "mock"

    def available(self) -> bool:
        return True

    def transcribe(self, audio_bytes: bytes, mime_type: str) -> TranscriptionResult:
        return TranscriptionResult(
            transcript="（ Mock 转写：已收到语音作答，请结合文字要点核对 ）",
            provider=self.name,
            degraded=True,
            duration_ms=0,
        )


class MockTTSProvider(TTSProvider):
    name = "mock"

    def available(self) -> bool:
        return True

    def synthesize(self, text: str) -> bytes:
        return b""  # 不产生真实音频，前端以文字呈现问题


class RealASRProvider(ASRProvider):
    """真实 ASR：凭证从 Settings 读，绝不硬编码；本期未激活。"""

    name = "real"

    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    def available(self) -> bool:
        key = self._settings.stt_api_key.strip()
        return (
            bool(key)
            and not key.startswith("YOUR_")
            and self._settings.voice_provider == "real"
        )

    def transcribe(self, audio_bytes: bytes, mime_type: str) -> TranscriptionResult:
        if not self.available():
            raise VoiceProviderUnavailable("真实 ASR 凭证未配置")
        raise VoiceProviderUnavailable("真实 ASR 的 HTTP 客户端未就绪")


class RealTTSProvider(TTSProvider):
    name = "real"

    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    def available(self) -> bool:
        key = self._settings.tts_api_key.strip()
        return (
            bool(key)
            and not key.startswith("YOUR_")
            and self._settings.voice_provider == "real"
        )

    def synthesize(self, text: str) -> bytes:
        if not self.available():
            raise VoiceProviderUnavailable("真实 TTS 凭证未配置")
        raise VoiceProviderUnavailable("真实 TTS 的 HTTP 客户端未就绪")


class AudioVault:
    """临时音频保管（3.2.1 第 3 条：临时文件限期删除）。

    - 只保存二进制到 `backend/.data/audio_tmp/`，文件名随机，不含用户标识；
    - `cleanup_expired()` 删除超过 `audio_retention_seconds` 的文件；
    - `purge()` 在转写完成后立即删除本次临时文件；
    - **不写审计日志**：调用方只能拿到 `audit_metadata()` 返回的元数据。
    """

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._dir = resolve_data_path(settings.audio_temp_dir)
        self._retention = settings.audio_retention_seconds

    @property
    def directory(self) -> Path:
        return self._dir

    def validate(self, filename: str, mime_type: str, size: int) -> None:
        if not filename or not any(
            filename.lower().endswith(suffix) for suffix in ALLOWED_AUDIO_SUFFIXES
        ):
            raise ApiError(ErrorCode.AUDIO_INVALID, "音频文件扩展名不合法", 422)
        if mime_type and mime_type not in ALLOWED_MIME_TYPES:
            raise ApiError(ErrorCode.AUDIO_INVALID, "音频 MIME 类型不合法", 422)
        if size <= 0 or size > MAX_AUDIO_BYTES:
            raise ApiError(
                ErrorCode.AUDIO_INVALID,
                f"音频大小须为 1-{MAX_AUDIO_BYTES} 字节",
                422,
            )

    def store(self, audio_bytes: bytes, suffix: str = ".webm") -> Path:
        import secrets

        self._dir.mkdir(parents=True, exist_ok=True)
        path = self._dir / ("audio_" + secrets.token_hex(12) + suffix)
        with path.open("wb") as handle:
            handle.write(audio_bytes)
            handle.flush()
            os.fsync(handle.fileno())
        return path

    @staticmethod
    def purge(path: Path) -> None:
        try:
            path.unlink(missing_ok=True)
        except OSError:
            logger.warning("audio.purge_failed")

    def cleanup_expired(self) -> int:
        """删除过期临时音频，返回删除数量。只留元数据，不留内容。"""
        if not self._dir.is_dir():
            return 0
        now = time.time()
        removed = 0
        for path in self._dir.glob("audio_*"):
            try:
                if path.is_file() and now - path.stat().st_mtime > self._retention:
                    path.unlink()
                    removed += 1
            except OSError:
                logger.warning("audio.cleanup_skip")
        logger.info("audio.cleanup_expired removed=%d", removed)
        return removed

    @staticmethod
    def audit_metadata(provider: str, model: str, duration_ms: int,
                       error_code: str, size: int, mime_type: str) -> Dict[str, Any]:
        """音频不进审计：只返回白名单元数据。"""
        return {
            "provider": provider,
            "model": model,
            "duration_ms": duration_ms,
            "error_code": error_code,
            "bytes": size,
            "mime_type": mime_type,
            "created_at": int(time.time()),
        }


def production_gate(settings: Settings) -> Dict[str, Any]:
    """3.2.1 第 4 条：生产门禁（fail-closed）。"""
    passed = settings.voice_provider != "mock"
    return {
        "production_enabled": passed,
        "provider": settings.voice_provider,
        "reason": (
            "真实语音 Provider 未启用，生产门禁 fail-closed"
            if not passed else "真实 Provider 已启用"
        ),
    }
