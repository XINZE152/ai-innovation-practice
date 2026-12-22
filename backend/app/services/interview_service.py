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
from app.services.db import MySQLDatabase
from app.services.storage import MySQLTableStore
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

ALLOWED_MODES = ("voice", "video")
STATES = ("created", "round_one", "round_two", "completed")
LEGAL_TRANSITIONS = {
    "created": ("round_one",),
    "round_one": ("round_two", "completed"),
    "round_two": ("completed",),
    "completed": (),
}
MAX_QUESTIONS_PER_ROUND = 3
_METRIC_MARKERS = ("例如", "比如", "数据", "因为", "结果", "验证", "%", "倍", "提升", "降低", "耗时", "QPS")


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
    mode: str = "voice"
    report: Optional[Dict[str, Any]] = None

    def public(self) -> Dict[str, Any]:
        return {
            "interview_id": self.interview_id,
            "user_id": self.user_id,
            "resume_id": self.resume_id,
            "mode": self.mode,
            "state": self.state,
            "round": self.round,
            "questions": list(self.questions),
            "answers": list(self.answers),
            "report": self.report,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }


def _resume_highlights(resume: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """提取本人简历中的关键锚点（标题/技能/项目/实习），绝不读取敏感照片或联系方式。"""
    if not isinstance(resume, dict):
        return {}
    skills = [str(s).strip() for s in resume.get("skills", []) if str(s).strip()][:5]
    projects = [
        str(p.get("title", "")).strip()
        for p in resume.get("projects", [])
        if isinstance(p, dict) and str(p.get("title", "")).strip()
    ][:3]
    internships = [
        f"{str(i.get('company', '')).strip()} {str(i.get('role', '')).strip()}".strip()
        for i in resume.get("internships", [])
        if isinstance(i, dict) and (str(i.get("company", "")).strip() or str(i.get("role", "")).strip())
    ][:2]
    return {
        "title": str(resume.get("title", "")).strip()[:60],
        "skills": skills,
        "projects": projects,
        "internships": internships,
    }


def _llm_round_questions(
    round_number: int, highlights: Dict[str, Any], settings: Settings
) -> Optional[List[Dict[str, str]]]:
    """仅当 LLM_PROVIDER=real 且配置了有效密钥时调用 OpenAI 兼容 API 生成口语化问题；任何失败返回 None。"""
    if getattr(settings, "llm_provider", "mock") != "real":
        return None
    api_key = getattr(settings, "llm_api_key", "").strip()
    base_url = getattr(settings, "llm_base_url", "").strip().rstrip("/")
    model = getattr(settings, "llm_model", "").strip()
    if not api_key or api_key.startswith("YOUR_") or not base_url or not model:
        return None
    if not any([highlights.get("title"), highlights.get("skills"), highlights.get("projects"), highlights.get("internships")]):
        return None
    import json as _json
    import re as _re

    stage = "一面（非专业动机+专业基础/项目核验）" if round_number == 1 else "二面（专业深度/瓶颈取舍+协作规划）"
    system_prompt = (
        "你是高校实习与校招模拟面试官。请根据候选人简历摘要生成 3 道口语化面试题，"
        "严格返回 JSON 数组，每个元素含 category(professional|non_professional)、"
        "depth(basic|deep)、text(字符串)。约束：每题不超过2句话且<=60字，禁止使用Markdown符号。"
    )
    user_prompt = f"轮次：{stage}\n简历摘要：{_json.dumps(highlights, ensure_ascii=False)}"
    try:
        import httpx

        resp = httpx.post(
            base_url + "/chat/completions",
            headers={"Authorization": "Bearer " + api_key, "Content-Type": "application/json"},
            json={
                "model": model,
                "messages": [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
                "temperature": 0.4,
                "stream": False,
            },
            timeout=15.0,
        )
        resp.raise_for_status()
        content = str(resp.json()["choices"][0]["message"]["content"] or "").strip()
        match = _re.search(r"\[.*\]", content, flags=_re.S)
        data = _json.loads(match.group(0) if match else content)
        if not isinstance(data, list) or len(data) < 3:
            return None
        items: List[Dict[str, str]] = []
        for raw in data[:3]:
            if not isinstance(raw, dict):
                return None
            text = str(raw.get("text", "")).strip()
            if not text:
                return None
            cat = str(raw.get("category", "professional"))
            if cat not in ("professional", "non_professional"):
                cat = "professional"
            depth = str(raw.get("depth", "deep" if round_number == 2 else "basic"))
            if depth not in ("basic", "deep"):
                depth = "deep" if round_number == 2 else "basic"
            items.append({"category": cat, "depth": depth, "text": text[:140]})
        return items
    except Exception as exc:
        logger.info("interview.llm_question_fallback reason=%s", type(exc).__name__)
        return None


def question_plan(
    round_number: int,
    resume_highlights: Optional[Dict[str, Any]] = None,
    settings: Optional[Settings] = None,
) -> List[Dict[str, str]]:
    """问题分层：优先 real LLM 读简历生成，失败/离线则使用结合简历锚点的个性化模板。"""
    highlights = resume_highlights or {}
    if settings is not None:
        generated = _llm_round_questions(round_number, highlights, settings)
        if generated:
            return generated

    top_project = (highlights.get("projects") or [""])[0]
    top_skill = (highlights.get("skills") or [""])[0]
    top_intern = (highlights.get("internships") or [""])[0]

    if round_number == 1:
        q_proj = (
            f"看到你简历里写了「{top_project}」，请介绍你的具体职责和最核心的一个技术难点。"
            if top_project else PROFESSIONAL_BASIC_QUESTIONS[0]
        )
        q_skill = (
            f"你提到了「{top_skill}」，请结合项目经历说说你用它解决过什么问题，或者踩过什么坑。"
            if top_skill else NON_PROFESSIONAL_QUESTIONS[1]
        )
        return [
            {"category": "non_professional", "depth": "basic",
             "text": NON_PROFESSIONAL_QUESTIONS[0]},
            {"category": "professional", "depth": "basic",
             "text": q_proj},
            {"category": "non_professional", "depth": "basic",
             "text": q_skill},
        ]

    q_deep1 = (
        f"如果在「{top_project}」中数据量或并发增长十倍，哪个环节会先成为瓶颈？你会怎么改造？"
        if top_project else PROFESSIONAL_DEEP_QUESTIONS[0]
    )
    q_deep2 = (
        f"结合你「{top_intern}」的经历，遇到过方案时延、成本与效果之间的取舍吗？你如何拍板？"
        if top_intern else PROFESSIONAL_DEEP_QUESTIONS[1]
    )
    return [
        {"category": "professional", "depth": "deep",
         "text": q_deep1},
        {"category": "professional", "depth": "deep",
         "text": q_deep2},
        {"category": "non_professional", "depth": "basic",
         "text": NON_PROFESSIONAL_QUESTIONS[2]},
    ]


def needs_followup(answer_text: str) -> bool:
    """追问规则：答案过短或缺少具体数据/案例时触发一条追问。"""
    stripped = answer_text.strip()
    if len(stripped) < 30:
        return True
    return not any(marker in stripped for marker in _METRIC_MARKERS)


def build_review_report(
    questions: List[Dict[str, Any]], answers: List[Dict[str, Any]]
) -> Dict[str, Any]:
    """根据完整问答生成结构化复盘报告（规则估算，标注需人工核对）。"""
    answer_map = {str(a.get("question_id", "")): str(a.get("answer_text", "")).strip() for a in answers}
    question_reviews: List[Dict[str, Any]] = []
    prof_hits = 0
    prof_total = 0
    metric_hits = 0
    long_hits = 0
    followup_count = sum(1 for q in questions if q.get("is_followup"))
    tips: List[str] = []

    for q in questions:
        qid = str(q.get("question_id", ""))
        if qid not in answer_map:
            continue
        ans = answer_map[qid]
        has_metric = any(m in ans for m in _METRIC_MARKERS)
        is_prof = q.get("category") == "professional"
        if is_prof:
            prof_total += 1
            if len(ans) >= 35 and has_metric:
                prof_hits += 1
        if has_metric:
            metric_hits += 1
        if len(ans) >= 35:
            long_hits += 1

        if len(ans) < 20:
            diag = "回答偏短，缺少背景、动作与结果展开。"
            sug = "建议按「背景-任务-行动-结果(STAR)」补齐到 3~5 句话，并给出你负责的具体细节。"
        elif not has_metric:
            diag = "表达较完整，但缺少量化数据或因果验证。"
            sug = "建议补充 1 个具体数字（如准确率、耗时、样本量或对比结果）提升说服力。"
        else:
            diag = "结构较清晰，已包含具体细节或结果支撑。"
            sug = "可进一步精炼开头结论句，把最亮眼的成果前置。"

        question_reviews.append({
            "question_id": qid,
            "round": int(q.get("round", 1)),
            "category": str(q.get("category", "professional")),
            "is_followup": bool(q.get("is_followup", False)),
            "question": str(q.get("text", "")),
            "answer_excerpt": (ans[:80] + "…") if len(ans) > 80 else ans,
            "diagnosis": diag,
            "suggestion": sug,
        })

    answered_n = max(1, len(question_reviews))
    professional = int(round(55 + 40 * (prof_hits / max(1, prof_total))))
    expression = int(round(55 + 40 * (long_hits / answered_n)))
    logic = int(round(50 + 45 * (metric_hits / answered_n)))
    overall = int(round((professional + expression + logic) / 3))

    if metric_hits < answered_n / 2:
        tips.append("在简历项目经历中补齐可核验的量化指标（如样本规模、接口响应或准确率变化）。")
    if long_hits < answered_n / 2:
        tips.append("在简历里为每个核心项目提炼 1 条「技术难点 + 排查过程」，面试时更有抓手。")
    if followup_count >= 2:
        tips.append("本次触发了多次追问，建议提前准备每个项目的 2 分钟深度复述版本。")
    if not tips:
        tips.append("整体完成度较好，建议结合目标岗位 JD 把匹配的技能标签前置到简历顶部。")

    summary = (
        f"共完成 {len(question_reviews)} 道问答（含 {followup_count} 次追问），"
        f"综合估算 {overall} 分。"
        + ("优势在于能结合细节与结果展开；" if metric_hits >= answered_n / 2 else "主要短板是缺少量化数据与结果验证；")
        + "建议对照逐题诊断优化下一次作答。"
    )
    return {
        "source": "rule_estimate",
        "overall_score": overall,
        "dimensions": {
            "professional": professional,
            "expression": expression,
            "logic": logic,
        },
        "followup_count": followup_count,
        "summary": summary,
        "question_reviews": question_reviews,
        "resume_fix_tips": tips,
        "disclaimer": "规则生成 / 需人工核对：本复盘报告仅用于模拟练习参考，不构成真实录用结论。",
    }


class InterviewService:
    def __init__(
        self,
        settings: Settings,
        asr: Optional[ASRProvider] = None,
        tts: Optional[TTSProvider] = None,
        events: Any = None,
        resumes: Any = None,
        db: Optional[MySQLDatabase] = None,
    ) -> None:
        self._settings = settings
        self._db = db or MySQLDatabase(settings)
        self._kv = MySQLTableStore(self._db, "interviews")
        self.lock = self._kv.lock
        self._asr = asr or MockASRProvider()
        self._tts = tts or MockTTSProvider()
        self._real_asr = RealASRProvider(settings)
        self._real_tts = RealTTSProvider(settings)
        self._vault = AudioVault(settings)
        # D6-01：Q5 三事件之一（interview_completed）写入共享 UsageEventStore
        self._events = events
        # FEAT-ITV-02：用于安全读取本人简历以生成针对性问题
        self._resumes = resumes

    @property
    def vault(self) -> AudioVault:
        return self._vault

    def _assert_logged_in(self, principal: Principal) -> None:
        if principal is None or principal.anonymous or not principal.user_id:
            raise ApiError(ErrorCode.UNAUTHORIZED, "需要登录", 401)
        allowed = self._settings.student_feature_allowed_roles or ("student",)
        if principal.role.value not in allowed:
            raise ApiError(ErrorCode.FORBIDDEN, "当前角色无模拟面试操作权限", 403)

    @staticmethod
    def _decode(raw: Dict[str, Any]) -> InterviewRecord:
        mode = str(raw.get("mode", "voice") or "voice")
        if mode not in ALLOWED_MODES:
            mode = "voice"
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
            mode=mode,
            report=raw.get("report") if isinstance(raw.get("report"), dict) else None,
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

    @staticmethod
    def _validate_mode(value: Any) -> str:
        if value is None or value == "":
            return "voice"
        mode = str(value).strip().lower()
        if mode not in ALLOWED_MODES:
            raise ApiError(ErrorCode.INVALID_PARAM, "mode 仅支持 voice 或 video", 422)
        return mode

    def _load_resume_highlights(
        self, resume_id: Optional[str], principal: Principal
    ) -> Dict[str, Any]:
        """安全读取本人简历摘要；越权/不存在时忽略不泄露。"""
        if not resume_id or self._resumes is None:
            return {}
        try:
            data = self._resumes.get(resume_id, principal)
            return _resume_highlights(data.get("resume"))
        except ApiError:
            return {}

    def create(self, raw: Any, principal: Principal) -> Dict[str, Any]:
        self._assert_logged_in(principal)
        if not isinstance(raw, dict):
            raise ApiError(ErrorCode.INVALID_PARAM, "请求体必须是 JSON 对象", 422)
        resume_id = self._validate_resume_id(raw.get("resume_id"))
        mode = self._validate_mode(raw.get("mode"))
        highlights = self._load_resume_highlights(resume_id, principal)
        now = int(time.time())
        plan = question_plan(1, highlights, self._settings)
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
            mode=mode,
            state="round_one",
            round=1,
            questions=questions,
            created_at=now,
            updated_at=now,
        )
        self._save(record)
        logger.info("interview.create id=%s state=round_one mode=%s",
                    record.interview_id[:12], mode)
        return {"interview": record.public(), "next_question": questions[0]}

    def list_mine(self, principal: Principal) -> Dict[str, Any]:
        """P1-2：列出当前登录学生本人的历史模拟面试记录（按更新时间倒序）。"""
        self._assert_logged_in(principal)
        with self.lock:
            rows = [
                raw for raw in self._kv.items().values()
                if str(raw.get("user_id", "")) == principal.user_id
            ]
        rows.sort(key=lambda item: int(item.get("updated_at", 0) or 0), reverse=True)
        items = []
        for raw in rows:
            rec = self._decode(raw)
            overall = rec.report.get("overall_score") if isinstance(rec.report, dict) else None
            items.append({
                "interview_id": rec.interview_id,
                "resume_id": rec.resume_id,
                "mode": rec.mode,
                "state": rec.state,
                "round": rec.round,
                "overall_score": overall,
                "created_at": rec.created_at,
                "updated_at": rec.updated_at,
            })
        return {"items": items, "total": len(items)}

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
        """提交一条作答，推进状态机；答案过短时生成追问，完成时生成复盘报告。"""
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
        if not target.get("is_followup") and needs_followup(answer_text):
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
            highlights = self._load_resume_highlights(record.resume_id, principal)
            for item in question_plan(2, highlights, self._settings):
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
            record.report = build_review_report(record.questions, record.answers)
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
