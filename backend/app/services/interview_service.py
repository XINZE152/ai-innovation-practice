"""二/6 模拟面试状态机与问题分层（D3-01）。

契约：docs/api/interviews.md。需求来源：二/6（Page 1，P015）
「AI 充当面试官，根据同学的简历，模仿面试官问问题……既有专业性深度问题，
又有非专业类问题，甚至可以一面、二面……不能是纯文字面试，必须支持电话或视频」。

本期实现（分支 A，依赖已就绪）：
- 状态机骨架：`created → round_one → round_two → completed`，合法迁移表 + 非法流转 409；
- 问题分层：一面 = 非专业类（自我介绍 / 动机）+ 专业基础；二面 = 专业深度 + 追问；
- 追问规则：答案过短 / 命中追问关键词时生成一条追问，计入轮次；
- ASR / TTS / LLM 走 `voice_provider.py` 的 Provider 抽象，本期默认 Mock；
- 音频上传：录音前单独授权、音频不进审计、只记元数据、临时文件限期删除。

标注：「尽可能接近真实面试」的可测判据依赖 T-02（Q8）确认；Q2 已定
MVP 只做应用内语音、视频列 P1，本期不实现真实电话拨号。
"""
from __future__ import annotations

import logging
import secrets
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from app.config import Settings
from app.core.errors import ApiError, ErrorCode
from app.core.security import Principal
from app.services.storage import JsonKVStore
from app.services.usage_events import record_event
from app.services.voice_provider import (
    ASRProvider,
    AudioVault,
    MockASRProvider,
    MockTTSProvider,
    RealASRProvider,
    RealTTSProvider,
    TTSProvider,
    VoiceProviderUnavailable,
    production_gate,
)

logger = logging.getLogger("app.interview")

ANSWER_MIN = 2
ANSWER_MAX = 4000
RESUME_ID_RE = __import__("re").compile(r"^res_[0-9a-f]{16}$")

# 问题分层：一面 / 二面，专业深度与非专业类混合
NON_PROFESSIONAL_QUESTIONS = (
    "请做一分钟自我介绍，并说明你为什么对本岗位感兴趣。",
    "请用 STAR 方式讲一次你与团队协作解决分歧的经历。",
    "你未来两年的学习计划是什么？希望在项目里承担什么角色？",
)
PROFESSIONAL_BASIC_QUESTIONS = (
    "请介绍你简历中最有代表性的一个项目，以及你承担的具体职责。",
    "你最熟悉的编程语言或框架是什么？举一个你踩过的坑与排查过程。",
    "请说明你在项目中如何验证模型或功能的效果。",
)
PROFESSIONAL_DEEP_QUESTIONS = (
    "如果模型在验证集表现好但线上明显下降，你会从哪些层面定位原因？",
    "请比较你使用过的两种方案在时延、成本与可维护性上的取舍。",
    "当数据量增长十倍，你的方案哪个环节先成为瓶颈，如何改造？",
)
FOLLOWUP_QUESTION = "刚才的回答能否补充一个具体数据或失败案例，说明你如何验证结论？"

STATES = ("created", "round_one", "round_two", "completed")
LEGAL_TRANSITIONS = {
    "created": ("round_one",),
    "round_one": ("round_two", "completed"),
    "round_two": ("completed",),
    "completed": (),
}
MAX_QUESTIONS_PER_ROUND = 3


@dataclass
class InterviewRecord:
    interview_id: str
    user_id: str
    resume_id: Optional[str]
    state: str
    round: int
    questions: List[Dict[str, Any]] = field(default_factory=list)
    answers: List[Dict[str, Any]] = field(default_factory=list)
    audit_metadata: List[Dict[str, Any]] = field(default_factory=list)
    created_at: int = 0
    updated_at: int = 0

    def public(self) -> Dict[str, Any]:
        return {
            "interview_id": self.interview_id,
            "user_id": self.user_id,
            "resume_id": self.resume_id,
            "state": self.state,
            "round": self.round,
            "questions": list(self.questions),
            "answers": list(self.answers),
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }


def question_plan(round_number: int) -> List[Dict[str, str]]:
    """问题分层：一面非专业 + 专业基础，二面专业深度。"""
    if round_number == 1:
        return [
            {"category": "non_professional", "depth": "basic",
             "text": NON_PROFESSIONAL_QUESTIONS[0]},
            {"category": "professional", "depth": "basic",
             "text": PROFESSIONAL_BASIC_QUESTIONS[0]},
            {"category": "non_professional", "depth": "basic",
             "text": NON_PROFESSIONAL_QUESTIONS[1]},
        ]
    return [
        {"category": "professional", "depth": "deep",
         "text": PROFESSIONAL_DEEP_QUESTIONS[0]},
        {"category": "professional", "depth": "deep",
         "text": PROFESSIONAL_DEEP_QUESTIONS[1]},
        {"category": "non_professional", "depth": "basic",
         "text": NON_PROFESSIONAL_QUESTIONS[2]},
    ]


def needs_followup(answer_text: str) -> bool:
    """追问规则：答案过短或缺少具体数据/案例时触发一条追问。"""
    stripped = answer_text.strip()
    if len(stripped) < 30:
        return True
    markers = ("例如", "比如", "数据", "因为", "结果", "验证", "%", "倍")
    return not any(marker in stripped for marker in markers)


class InterviewService:
    def __init__(self, settings: Settings, asr: Optional[ASRProvider] = None,
                 tts: Optional[TTSProvider] = None, events: Any = None) -> None:
        self._settings = settings
        self._kv = JsonKVStore(settings.interviews_file, "interviews")
        self.lock = self._kv.lock
        self._asr = asr or MockASRProvider()
        self._tts = tts or MockTTSProvider()
        self._real_asr = RealASRProvider(settings)
        self._real_tts = RealTTSProvider(settings)
        self._vault = AudioVault(settings)
        # D6-01：Q5 三事件之一（interview_completed）写入共享 UsageEventStore
        self._events = events

    @property
    def vault(self) -> AudioVault:
        return self._vault

    @staticmethod
    def _assert_logged_in(principal: Principal) -> None:
        if principal is None or principal.anonymous or not principal.user_id:
            raise ApiError(ErrorCode.UNAUTHORIZED, "需要登录", 401)

    @staticmethod
    def _decode(raw: Dict[str, Any]) -> InterviewRecord:
        return InterviewRecord(
            interview_id=str(raw["interview_id"]),
            user_id=str(raw["user_id"]),
            resume_id=raw.get("resume_id"),
            state=str(raw["state"]),
            round=int(raw["round"]),
            questions=list(raw.get("questions", [])),
            answers=list(raw.get("answers", [])),
            audit_metadata=list(raw.get("audit_metadata", [])),
            created_at=int(raw["created_at"]),
            updated_at=int(raw["updated_at"]),
        )

    def _encode(self, record: InterviewRecord) -> Dict[str, Any]:
        payload = record.public()
        payload["audit_metadata"] = list(record.audit_metadata)
        return payload

    def _save(self, record: InterviewRecord) -> None:
        with self.lock:
            self._kv.put(record.interview_id, self._encode(record))

    @staticmethod
    def _validate_resume_id(value: Any) -> Optional[str]:
        if value is None or value == "":
            return None
        if not isinstance(value, str) or not RESUME_ID_RE.match(value):
            raise ApiError(ErrorCode.INVALID_PARAM, "resume_id 格式不合法", 422)
        return value

    def create(self, raw: Any, principal: Principal) -> Dict[str, Any]:
        self._assert_logged_in(principal)
        if not isinstance(raw, dict):
            raise ApiError(ErrorCode.INVALID_PARAM, "请求体必须是 JSON 对象", 422)
        resume_id = self._validate_resume_id(raw.get("resume_id"))
        now = int(time.time())
        plan = question_plan(1)
        questions = [
            {
                "question_id": "q_" + secrets.token_hex(6),
                "round": 1,
                "category": item["category"],
                "depth": item["depth"],
                "text": item["text"],
                "is_followup": False,
            }
            for item in plan
        ]
        record = InterviewRecord(
            interview_id="itv_" + secrets.token_hex(8),
            user_id=principal.user_id,
            resume_id=resume_id,
            state="round_one",
            round=1,
            questions=questions,
            created_at=now,
            updated_at=now,
        )
        self._save(record)
        logger.info("interview.create id=%s state=round_one",
                    record.interview_id[:12])
        return {"interview": record.public(), "next_question": questions[0]}

    def get(self, interview_id: str, principal: Principal) -> Dict[str, Any]:
        self._assert_logged_in(principal)
        with self.lock:
            raw = self._kv.get(interview_id)
        if raw is None:
            raise ApiError(ErrorCode.INTERVIEW_NOT_FOUND, "面试不存在", 404)
        if raw.get("user_id") != principal.user_id:
            raise ApiError(ErrorCode.FORBIDDEN, "无权查看他人面试", 403)
        record = self._decode(raw)
        pending = [q for q in record.questions if not q.get("answered")]
        return {
            "interview": record.public(),
            "next_question": pending[0] if pending else None,
            "production_gate": production_gate(self._settings),
        }

    def answer(self, interview_id: str, raw: Any, principal: Principal) -> Dict[str, Any]:
        """提交一条作答，推进状态机；答案过短时生成追问。"""
        self._assert_logged_in(principal)
        if not isinstance(raw, dict):
            raise ApiError(ErrorCode.INVALID_PARAM, "请求体必须是 JSON 对象", 422)
        question_id = str(raw.get("question_id") or "")
        answer_text = raw.get("answer_text")
        if not question_id or not isinstance(answer_text, str):
            raise ApiError(ErrorCode.INVALID_PARAM, "question_id 与 answer_text 必填", 422)
        if not (ANSWER_MIN <= len(answer_text.strip()) <= ANSWER_MAX):
            raise ApiError(
                ErrorCode.INVALID_PARAM,
                f"作答长度须为 {ANSWER_MIN}-{ANSWER_MAX}",
                422,
            )
        with self.lock:
            stored = self._kv.get(interview_id)
        if stored is None:
            raise ApiError(ErrorCode.INTERVIEW_NOT_FOUND, "面试不存在", 404)
        if stored.get("user_id") != principal.user_id:
            raise ApiError(ErrorCode.FORBIDDEN, "无权操作他人面试", 403)
        record = self._decode(stored)
        if record.state == "completed":
            raise ApiError(
                ErrorCode.INTERVIEW_INVALID_STATE, "面试已结束，不能继续作答", 409
            )
        target = next(
            (q for q in record.questions
             if q["question_id"] == question_id and not q.get("answered")),
            None,
        )
        if target is None:
            raise ApiError(ErrorCode.INVALID_PARAM, "问题不存在或已作答", 422)

        target["answered"] = True
        record.answers.append(
            {"question_id": question_id, "answer_text": answer_text,
             "round": record.round, "created_at": int(time.time())}
        )
        followup = None
        if needs_followup(answer_text):
            followup = {
                "question_id": "q_" + secrets.token_hex(6),
                "round": record.round,
                "category": target["category"],
                "depth": "deep" if record.round == 2 else "basic",
                "text": FOLLOWUP_QUESTION,
                "is_followup": True,
            }
            record.questions.append(followup)

        pending = [q for q in record.questions if not q.get("answered")]
        completed_now = False
        if not pending and record.round == 1:
            # 一面结束 → 二面（合法迁移 round_one → round_two）
            if "round_two" not in LEGAL_TRANSITIONS[record.state]:
                raise ApiError(
                    ErrorCode.INTERVIEW_INVALID_STATE, "非法状态流转", 409
                )
            record.state = "round_two"
            record.round = 2
            for item in question_plan(2):
                record.questions.append(
                    {
                        "question_id": "q_" + secrets.token_hex(6),
                        "round": 2,
                        "category": item["category"],
                        "depth": item["depth"],
                        "text": item["text"],
                        "is_followup": False,
                    }
                )
            pending = [q for q in record.questions if not q.get("answered")]
        elif not pending and record.round == 2:
            if "completed" not in LEGAL_TRANSITIONS[record.state]:
                raise ApiError(
                    ErrorCode.INTERVIEW_INVALID_STATE, "非法状态流转", 409
                )
            record.state = "completed"
            completed_now = True

        record.updated_at = int(time.time())
        self._save(record)
        if completed_now:
            # D6-01：Q5 三事件之一；每完成一场面试写一条，失败不阻断作答响应
            record_event(
                self._events, "interview_completed", principal.user_id, "ok"
            )
        logger.info("interview.answer id=%s state=%s followup=%s",
                    interview_id[:12], record.state, bool(followup))
        return {
            "interview": record.public(),
            "followup": followup,
            "next_question": pending[0] if pending else None,
        }

    def upload_audio(self, interview_id: str, filename: str, mime_type: str,
                     audio_bytes: bytes, consent: bool,
                     principal: Principal) -> Dict[str, Any]:
        """音频上传（3.2.1 裁剪后四原则）。

        - 录音前单独授权：consent=False → 403；
        - 音频不进审计：只在 audit_metadata 留白名单元数据；
        - 临时音频限期删除：转写后立即 purge，并提供 cleanup_expired()；
        - 密钥不进代码/日志：Provider 从 Settings 读凭证，Mock 无凭证。
        """
        self._assert_logged_in(principal)
        if not consent:
            raise ApiError(
                ErrorCode.AUDIO_CONSENT_REQUIRED,
                "录音前须单独授权", 403,
            )
        with self.lock:
            stored = self._kv.get(interview_id)
        if stored is None:
            raise ApiError(ErrorCode.INTERVIEW_NOT_FOUND, "面试不存在", 404)
        if stored.get("user_id") != principal.user_id:
            raise ApiError(ErrorCode.FORBIDDEN, "无权操作他人面试", 403)
        record = self._decode(stored)
        if record.state == "completed":
            raise ApiError(
                ErrorCode.INTERVIEW_INVALID_STATE, "面试已结束，不能上传音频", 409
            )
        self._vault.validate(filename, mime_type, len(audio_bytes))

        suffix = "." + filename.rsplit(".", 1)[-1].lower()
        temp_path = self._vault.store(audio_bytes, suffix)
        provider: ASRProvider = self._asr
        degraded = True
        error_code = "OK"
        transcript = ""
        try:
            if self._real_asr.available():
                provider = self._real_asr
            try:
                result = provider.transcribe(audio_bytes, mime_type)
                transcript = result.transcript
                degraded = result.degraded
            except VoiceProviderUnavailable:
                provider = MockASRProvider()
                result = provider.transcribe(audio_bytes, mime_type)
                transcript = result.transcript
                degraded = True
                error_code = "REAL_PROVIDER_FALLBACK"
        finally:
            self._vault.purge(temp_path)  # 临时音频立即删除

        metadata = self._vault.audit_metadata(
            provider=provider.name,
            model="mock-asr-v1" if degraded else "real-asr",
            duration_ms=0,
            error_code=error_code,
            size=len(audio_bytes),
            mime_type=mime_type,
        )
        record.audit_metadata.append(metadata)
        record.updated_at = int(time.time())
        self._save(record)
        logger.info("interview.audio id=%s provider=%s degraded=%s bytes=%d",
                    interview_id[:12], provider.name, degraded, len(audio_bytes))
        return {
            "interview_id": interview_id,
            "transcript": transcript,
            "provider": provider.name,
            "degraded": degraded,
            "metadata": metadata,   # 只含元数据，无音频原文 / 转写文本 / URL / 密钥
            "temp_file_purged": not temp_path.exists(),
            "production_gate": production_gate(self._settings),
        }

    def cleanup_expired_audio(self) -> int:
        return self._vault.cleanup_expired()
