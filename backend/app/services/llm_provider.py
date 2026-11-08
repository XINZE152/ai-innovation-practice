"""R-03 AI 技能分析：Provider 抽象 + Mock 兜底（D2-01）。

契约：docs/api/skills.md。需求来源：二/3（Page 1，P012）
「用 AI 分析企业的需求，根据企业信息、招聘岗位描述，分析出需要掌握的技能」。

- LLMProvider 接口 + MockProvider（关键词匹配，可验证）+ RealProvider（读 LLM_API_KEY）。
- 本期默认 MockProvider：`.env.example` 中 LLM_API_KEY 仍为 YOUR_LLM_API_KEY 占位，
  且本轮边界不调用外部服务、不安装依赖。切换方式见 docs/决策记录.md §7。
- 真实 Provider 不可用时自动切 Mock 并在响应置 degraded=true，不返回 500。
- AI 输出质量阈值依赖 T-02（Q8）确认；本期只保证「≥3 条技能标签」数量要求。
"""
from __future__ import annotations

import logging
import re
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

from app.config import Settings
from app.core.errors import ApiError, ErrorCode
from app.core.security import Principal

logger = logging.getLogger("app.skills")

JD_MIN = 30
JD_MAX = 20_000
JOB_ID_RE = re.compile(r"^job_[0-9a-f]{16}$")
# Q8 未确认前的临时阈值：低于此置信度进入待确认队列
CONFIDENCE_REVIEW_THRESHOLD = 0.6


class ProviderUnavailable(RuntimeError):
    """Provider 当前不可用，应由上层切换到兜底实现。"""


@dataclass(frozen=True)
class SkillTag:
    name: str
    confidence: float
    source: str

    def public(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "confidence": self.confidence,
            "source": self.source,
        }


@dataclass(frozen=True)
class ProviderResult:
    tags: List[SkillTag]
    provider: str
    degraded: bool
    degraded_reason: Optional[str] = None


class LLMProvider(ABC):
    name = "base"

    @abstractmethod
    def available(self) -> bool:
        """当前是否具备可用条件（凭证、客户端、配置）。"""

    @abstractmethod
    def analyze(self, jd_text: str) -> ProviderResult:
        """分析 JD 并返回技能标签。"""


class MockProvider(LLMProvider):
    """关键词匹配兜底：完全离线、结果可复现、保证 ≥3 条技能标签。"""

    name = "mock"

    KEYWORD_MAP = {
        "python": "Python",
        "java": "Java",
        "c++": "C++",
        "javascript": "JavaScript",
        "机器学习": "机器学习",
        "深度学习": "深度学习",
        "神经网络": "神经网络",
        "pytorch": "PyTorch",
        "tensorflow": "TensorFlow",
        "transformer": "Transformer",
        "nlp": "自然语言处理",
        "自然语言": "自然语言处理",
        "计算机视觉": "计算机视觉",
        "cv": "计算机视觉",
        "大模型": "大语言模型应用",
        "llm": "大语言模型应用",
        "rag": "检索增强生成",
        "prompt": "提示工程",
        "sql": "SQL",
        "数据库": "数据库",
        "数据分析": "数据分析",
        "数据处理": "数据处理",
        "fastapi": "FastAPI",
        "flask": "Flask",
        "react": "React",
        "vue": "Vue",
        "docker": "Docker",
        "linux": "Linux",
        "git": "Git",
        "算法": "算法设计",
        "项目管理": "项目管理",
        "团队": "团队协作",
        "沟通": "沟通协作",
        "部署": "服务部署",
        "测试": "软件测试",
    }
    GENERIC_TAGS = ("问题分析", "持续学习", "文档表达")

    def available(self) -> bool:
        return True

    def analyze(self, jd_text: str) -> ProviderResult:
        text = jd_text.lower()
        hits: Dict[str, int] = {}
        for keyword, skill in self.KEYWORD_MAP.items():
            count = text.count(keyword.lower())
            if count:
                hits[skill] = hits.get(skill, 0) + count
        ordered = sorted(hits.items(), key=lambda item: (-item[1], item[0]))
        tags = [
            SkillTag(
                name=name,
                confidence=round(min(0.95, 0.6 + 0.1 * min(count, 4)), 2),
                source="keyword",
            )
            for name, count in ordered[:8]
        ]
        existing = {tag.name for tag in tags}
        for name in self.GENERIC_TAGS:
            if len(tags) >= 3:
                break
            if name not in existing:
                tags.append(SkillTag(name=name, confidence=0.5, source="generic"))
                existing.add(name)
        while len(tags) < 3:
            tags.append(
                SkillTag(name=f"通用能力{len(tags) + 1}", confidence=0.5, source="generic")
            )
        return ProviderResult(
            tags=tags,
            provider=self.name,
            degraded=True,
            degraded_reason="mock_keyword_match",
        )


class RealProvider(LLMProvider):
    """真实大模型 Provider：凭证从 Settings 读取，绝不硬编码。

    本轮边界不调用外部服务、不安装 HTTP 客户端依赖；因此即使凭证有效，
    analyze() 也会抛 ProviderUnavailable，由 SkillAnalyzer 切换到 MockProvider。
    凭证填写且依赖就绪后，在此处接入真实 HTTP 调用（切换方式见决策记录 §7）。
    """

    name = "real"

    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    def available(self) -> bool:
        key = self._settings.llm_api_key.strip()
        return (
            bool(key)
            and not key.startswith("YOUR_")
            and self._settings.llm_provider == "real"
        )

    def analyze(self, jd_text: str) -> ProviderResult:
        if not self.available():
            raise ProviderUnavailable("真实 Provider 凭证未配置或模式未启用")
        raise ProviderUnavailable("真实 Provider 的 HTTP 客户端未就绪")


class SkillAnalyzer:
    """R-03 业务门面：入参校验 → Provider 选择/降级 → 结果封装。"""

    def __init__(self, settings: Settings, job_service: Any = None) -> None:
        self._settings = settings
        self._real = RealProvider(settings)
        self._mock = MockProvider()
        self._jobs = job_service

    @property
    def real_provider(self) -> RealProvider:
        return self._real

    @staticmethod
    def _assert_logged_in(principal: Principal) -> None:
        if principal is None or principal.anonymous or not principal.user_id:
            raise ApiError(ErrorCode.UNAUTHORIZED, "需要登录", 401)

    @staticmethod
    def _validate(raw: Any) -> Tuple[str, Optional[str]]:
        if not isinstance(raw, dict):
            raise ApiError(ErrorCode.INVALID_PARAM, "请求体必须是 JSON 对象", 422)
        jd_text = str(raw.get("jd_text") or "").strip()
        if len(jd_text) < JD_MIN:
            raise ApiError(
                ErrorCode.JD_TOO_SHORT,
                f"JD 原文不得少于 {JD_MIN} 字",
                422,
            )
        if len(jd_text) > JD_MAX:
            raise ApiError(
                ErrorCode.INVALID_PARAM,
                f"JD 原文长度不得超过 {JD_MAX} 字",
                422,
            )
        job_id = raw.get("job_id")
        if job_id is not None:
            if not isinstance(job_id, str) or not JOB_ID_RE.match(job_id):
                raise ApiError(ErrorCode.INVALID_PARAM, "岗位 ID 格式不合法", 422)
        return jd_text, job_id

    def _mock_result(self, jd_text: str, reason: str) -> ProviderResult:
        try:
            result = self._mock.analyze(jd_text)
        except Exception:
            logger.error("skills.mock_provider_failed")
            raise ApiError(
                ErrorCode.LLM_UNAVAILABLE,
                "技能分析服务暂时不可用",
                503,
            )
        return ProviderResult(
            tags=result.tags,
            provider="mock",
            degraded=True,
            degraded_reason=reason,
        )

    def _run_provider(self, jd_text: str) -> ProviderResult:
        if self._settings.llm_provider == "real":
            if self._real.available():
                try:
                    return self._real.analyze(jd_text)
                except ProviderUnavailable:
                    logger.info("skills.real_provider_unavailable")
            return self._mock_result(jd_text, "real_provider_unavailable")
        return self._mock_result(jd_text, "default_mock_mode")

    def analyze(self, raw: Any, principal: Principal) -> Dict[str, Any]:
        self._assert_logged_in(principal)
        jd_text, job_id = self._validate(raw)
        if job_id is not None and self._jobs is not None:
            if self._jobs.get(job_id) is None:
                raise ApiError(ErrorCode.JOB_NOT_FOUND, "关联的岗位不存在", 404)
        result = self._run_provider(jd_text)
        tags = result.tags[:8]
        pending_review = result.degraded or any(
            tag.confidence < CONFIDENCE_REVIEW_THRESHOLD for tag in tags
        )
        logger.info(
            "skills.analyze provider=%s degraded=%s count=%d",
            result.provider,
            result.degraded,
            len(tags),
        )
        return {
            "skills": [tag.public() for tag in tags],
            "count": len(tags),
            "provider": result.provider,
            "degraded": result.degraded,
            "degraded_reason": result.degraded_reason,
            "pending_review": pending_review,
            "job_id": job_id,
            "analyzed_at": int(time.time()),
        }
