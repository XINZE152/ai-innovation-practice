"""R-03 AI 技能分析：Provider 抽象 + Mock 兜底（D2-01）。

契约：docs/api/skills.md。需求来源：二/3（Page 1，P012）
「用 AI 分析企业的需求，根据企业信息、招聘岗位描述，分析出需要掌握的技能」。

- LLMProvider 接口 + MockProvider（关键词匹配，可验证）+ RealProvider（httpx 调
  OpenAI 兼容 `/chat/completions`，凭证 / BASE_URL / MODEL 全部从 Settings 读取）。
- 默认仍为 MockProvider（`LLM_PROVIDER=mock`）；切 real 需由项目负责人填写 .env 真值。
- 真实 Provider 超时 / 401 / 返回不可解析时抛 ProviderUnavailable，由
  `SkillAnalyzer._run_provider()` 自动切 Mock：响应 `provider=mock`、
  `degraded=true`、`degraded_reason=real_provider_unavailable`，仍返回 200 而非 500。
- 不新增第三方依赖：`httpx` 已在 `backend/requirements.txt` 中（延迟导入，保持
  service 层在依赖缺失时仍可加载）；日志只记异常类型，不打印 key / JD 原文 / 响应体。
- AI 输出质量阈值依赖 T-02（Q8）确认；本期只保证「≥3 条技能标签」数量要求。
"""
from __future__ import annotations

import json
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

# PRELAUNCH-01：真实 Provider（OpenAI 兼容 /chat/completions）调用参数
# 超时后一律抛 ProviderUnavailable → 上层降级 Mock，不拖垮页面（配合前端 30s 超时）
LLM_TIMEOUT_SECONDS = 20.0
LLM_MAX_TAGS = 8
LLM_TAG_MAX_LEN = 64
LLM_SYSTEM_PROMPT = (
    "你是招聘岗位技能抽取器。从岗位描述中抽取需要掌握的技能，"
    "只返回 JSON 数组，元素为技能名称字符串，最多 8 个；"
    "不要输出解释、Markdown 代码块或多余文字。"
)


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


def _parse_skill_names(content: Any) -> List[str]:
    """把 LLM 返回的文本解析成技能名数组。

    兼容三种常见返回：裸 JSON 数组、`{"skills": [...]}`、以及被 ```json 代码块
    包裹的内容；元素可为字符串或 `{"name"|"skill_name": ...}`。解析失败抛
    ValueError，由调用方统一转成 ProviderUnavailable。
    """
    text = str(content or "").strip()
    if text.startswith("```"):
        text = text.split("\n", 1)[-1] if "\n" in text else ""
        text = text.rsplit("```", 1)[0].strip()
    data = json.loads(text)
    if isinstance(data, dict):
        data = data.get("skills", data.get("data", []))
    if not isinstance(data, list):
        raise ValueError("LLM 响应不是 JSON 数组")
    names: List[str] = []
    seen = set()
    for item in data:
        raw = (
            item.get("name", item.get("skill_name", ""))
            if isinstance(item, dict) else item
        )
        name = str(raw or "").strip()[:LLM_TAG_MAX_LEN]
        if not name or name.lower() in seen:
            continue
        seen.add(name.lower())
        names.append(name)
        if len(names) >= LLM_MAX_TAGS:
            break
    return names


class RealProvider(LLMProvider):
    """真实大模型 Provider：凭证 / 地址 / 模型全部从 Settings 读取，绝不硬编码。

    PRELAUNCH-01：用现有 `httpx` 调 OpenAI 兼容 `/chat/completions`（DeepSeek
    `https://api.deepseek.com/v1`、通义千问 compatible-mode 均可）。任何失败
    （超时、401、非 2xx、响应不可解析）都抛 `ProviderUnavailable`，交给
    `SkillAnalyzer._run_provider()` 降级到 MockProvider；**本类不自行造 Mock 结果**，
    避免降级口径出现两套实现。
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
        settings = self._settings
        base_url = settings.llm_base_url.strip().rstrip("/")
        model = settings.llm_model.strip()
        if not base_url or not model:
            raise ProviderUnavailable("真实 Provider 的 BASE_URL / MODEL 未配置")
        try:
            # 延迟导入：业务层在依赖缺失时仍可被测试加载；不新增 requirements 条目
            import httpx

            response = httpx.post(
                base_url + "/chat/completions",
                headers={
                    "Authorization": "Bearer " + settings.llm_api_key,
                    "Content-Type": "application/json",
                },
                json={
                    "model": model,
                    "messages": [
                        {"role": "system", "content": LLM_SYSTEM_PROMPT},
                        {"role": "user", "content": jd_text[:JD_MAX]},
                    ],
                    "temperature": 0.2,
                    "stream": False,
                },
                timeout=LLM_TIMEOUT_SECONDS,
            )
            response.raise_for_status()  # 401 / 429 / 5xx 一律走降级
            content = response.json()["choices"][0]["message"]["content"]
            names = _parse_skill_names(content)
            if not names:
                raise ValueError("LLM 未返回有效技能标签")
        except Exception as exc:
            # 只记异常类型：绝不打印密钥、JD 原文、URL 或响应体（3.2）
            logger.info(
                "skills.real_provider_unavailable reason=%s", type(exc).__name__
            )
            raise ProviderUnavailable("真实 Provider 调用失败") from None
        tags = [
            SkillTag(name=name, confidence=0.9, source="llm")
            for name in names[:LLM_MAX_TAGS]
        ]
        return ProviderResult(tags=tags, provider=self.name, degraded=False)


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
