"""二/7 人岗推荐、定制简历与批量下载（D4-01）。

契约：docs/api/recommendations.md。需求来源：二/7（Page 1，P016）
「根据企业对人才的时间、技能要求自动推荐学生，并生成针对该企业的简历，
供老师或企业批量下载」。

设计（规则算法，不用 LLM；6.1 轻量评判见 docs/决策记录.md §9.2）：
- 岗位要求技能：复用 R-03 的 MockProvider 对 jd_text 做离线关键词分析（同源、
  可复核、无外部依赖），不再引入新的 AI 服务。
- 匹配度 = 0.6 * 交集覆盖率 + 0.4 * 熟练度加权（自评 level 0-4）；
  附 matched_skills / missing_skills（缺项清单）。
- 「时间要求」：岗位 internship_period 与学生 available_period 做区间重叠
  判断（Q8 临时口径，依赖 T-02 确认）；默认不据此淘汰。
- 定制简历：复用二/5 的 validate_resume_payload / render_html /
  estimate_pages 固定 A4 模板（2.4 第 4 条复用，不重复造轮子），不落库。
- 批量下载：标准库 zipfile 打包 HTML 简历 + manifest.json；逐份校验
  export_authorized（默认 false），未授权者排除；写 usage_event 留痕。

安全（3.1/3.2/3.3）：入参类型/长度/格式/枚举校验；角色权限由 require()
依赖收口，业务层再做匿名/越权纵深防御；日志不打印 jd_text、学生名单、
简历正文、令牌或密钥；usage_event 只含元数据。
"""
from __future__ import annotations

import base64
import csv
import hashlib
import io
import json
import logging
import re
import secrets
import time
import zipfile
from datetime import date
from typing import Any, Dict, List, Optional, Tuple

from app.config import Settings
from app.core.errors import ApiError, ErrorCode
from app.core.security import Principal
from app.services.llm_provider import MockProvider
from app.services.resume_service import (
    MAX_PAGE_LIMIT,
    estimate_pages,
    render_html,
)
from app.services.usage_events import UsageEventStore

logger = logging.getLogger("app.recommendations")

JOB_ID_RE = re.compile(r"^job_[0-9a-f]{16}$")
USER_ID_RE = re.compile(r"^usr_[0-9a-f]{16}$")
ALGORITHM_NAME = "skill_intersection_plus_level_v1"
ALGORITHM_FORMULA = (
    "0.6*len(matched)/len(required) + 0.4*sum(level)/(4*len(required))"
)
MAX_REQUIRED_SKILLS = 8
DEFAULT_LIMIT = 20
MAX_LIMIT = 50
# 区间解析：形如 "2027-03-01 至 2027-06-30" / "~" / "—" / "-"
_PERIOD_DATE_RE = re.compile(r"(\d{4})-(\d{1,2})-(\d{1,2})")
_PERIOD_SPLIT_RE = re.compile(r"\s*(?:至|~|～|—|–|\.\.)\s*")


# ---------------------------------------------------------------------------
# 校验器（3.1）
# ---------------------------------------------------------------------------

def _validate_job_id(raw: Any) -> str:
    if not isinstance(raw, str) or not JOB_ID_RE.match(raw):
        raise ApiError(ErrorCode.INVALID_PARAM, "岗位 ID 格式不合法", 422)
    return raw


def _validate_user_id(raw: Any, field: str = "student_id") -> str:
    if not isinstance(raw, str) or not USER_ID_RE.match(raw):
        raise ApiError(ErrorCode.INVALID_PARAM, f"{field} 格式不合法", 422)
    return raw


def _validate_query(raw: Any) -> Dict[str, Any]:
    if not isinstance(raw, dict):
        raise ApiError(ErrorCode.INVALID_PARAM, "请求体必须是 JSON 对象", 422)
    job_id = _validate_job_id(raw.get("job_id"))

    min_score = raw.get("min_match_score")
    if min_score is not None:
        if isinstance(min_score, bool) or not isinstance(min_score, (int, float)):
            raise ApiError(ErrorCode.INVALID_PARAM, "min_match_score 须为 0-1 数值", 422)
        if not (0 <= float(min_score) <= 1):
            raise ApiError(ErrorCode.INVALID_PARAM, "min_match_score 须为 0-1 数值", 422)
        min_score = float(min_score)

    require_period = raw.get("require_period_match", False)
    if not isinstance(require_period, bool):
        raise ApiError(ErrorCode.INVALID_PARAM, "require_period_match 须为布尔值", 422)

    limit = raw.get("limit", DEFAULT_LIMIT)
    if limit is None:
        limit = DEFAULT_LIMIT
    if isinstance(limit, bool) or not isinstance(limit, int) or not (1 <= limit <= MAX_LIMIT):
        raise ApiError(
            ErrorCode.INVALID_PARAM, f"limit 须为 1-{MAX_LIMIT} 的整数", 422
        )

    student_ids = raw.get("student_ids")
    if student_ids is not None:
        if not isinstance(student_ids, list) or len(student_ids) > MAX_LIMIT:
            raise ApiError(
                ErrorCode.INVALID_PARAM, f"student_ids 须为数组且不超过 {MAX_LIMIT} 项", 422
            )
        student_ids = [_validate_user_id(item, "student_ids[]") for item in student_ids]

    return {
        "job_id": job_id,
        "min_match_score": min_score,
        "require_period_match": require_period,
        "limit": limit,
        "student_ids": student_ids,
    }


def _validate_custom_resume(raw: Any) -> Tuple[str, str]:
    if not isinstance(raw, dict):
        raise ApiError(ErrorCode.INVALID_PARAM, "请求体必须是 JSON 对象", 422)
    return _validate_job_id(raw.get("job_id")), _validate_user_id(raw.get("student_id"))


def _validate_download(raw: Any, limit: int) -> Tuple[str, List[str]]:
    if not isinstance(raw, dict):
        raise ApiError(ErrorCode.INVALID_PARAM, "请求体必须是 JSON 对象", 422)
    job_id = _validate_job_id(raw.get("job_id"))
    ids = raw.get("student_ids")
    if not isinstance(ids, list) or not ids:
        raise ApiError(ErrorCode.INVALID_PARAM, "student_ids 须为非空数组", 422)
    validated = [_validate_user_id(item, "student_ids[]") for item in ids]
    # 去重且保序
    unique = list(dict.fromkeys(validated))
    if len(unique) > limit:
        raise ApiError(
            ErrorCode.TOO_MANY_STUDENTS,
            f"单个下载包最多 {limit} 人，当前 {len(unique)} 人",
            422,
        )
    return job_id, unique


# ---------------------------------------------------------------------------
# 时间区间（Q8 临时口径）
# ---------------------------------------------------------------------------

def _parse_period(text: Any) -> Optional[Tuple[date, date]]:
    """把 "YYYY-MM-DD 至 YYYY-MM-DD" 解析为日期区间；无法解析返回 None。"""
    if not isinstance(text, str) or not text.strip():
        return None
    parts = _PERIOD_SPLIT_RE.split(text.strip())
    found: List[date] = []
    for part in parts:
        match = _PERIOD_DATE_RE.search(part)
        if match is None:
            continue
        try:
            found.append(date(int(match.group(1)), int(match.group(2)), int(match.group(3))))
        except ValueError:
            continue
    if len(found) >= 2:
        return (min(found[0], found[1]), max(found[0], found[1]))
    return None


def periods_overlap(job_period: Any, student_period: Any) -> Optional[bool]:
    """两侧区间是否重叠；任一侧无法解析返回 None（不据此淘汰）。"""
    left, right = _parse_period(job_period), _parse_period(student_period)
    if left is None or right is None:
        return None
    return left[0] <= right[1] and right[0] <= left[1]


# ---------------------------------------------------------------------------
# CSV 防公式注入与安全转义（PROJECT_RULES.md 7.8）
# ---------------------------------------------------------------------------

def _csv_cell(value: Any) -> str:
    text = str(value if value is not None else "")
    if text and text[0] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + text
    return text


# ---------------------------------------------------------------------------
# 匹配算法（规则算法，可复核）
# ---------------------------------------------------------------------------

def _extract_skill_names(tags: List[Any]) -> List[str]:
    names: List[str] = []
    seen = set()
    for tag in tags:
        raw_name = (
            tag.get("name", "")
            if isinstance(tag, dict)
            else getattr(tag, "name", "")
        )
        cleaned = str(raw_name or "").strip()
        key = cleaned.lower()
        if key and key not in seen:
            seen.add(key)
            names.append(cleaned)
        if len(names) >= MAX_REQUIRED_SKILLS:
            break
    return names


def _required_skills(jd_text: str) -> List[str]:
    result = MockProvider().analyze(jd_text)
    return _extract_skill_names(result.tags)


def _score(required: List[str], profile: Dict[str, Any]) -> Dict[str, Any]:
    """对单个学生算匹配明细；profile 为 ProfileService._meta 归一结构。"""
    levels: Dict[str, int] = {}
    for item in profile.get("skills", []):
        if not isinstance(item, dict):
            continue
        name = str(item.get("skill_name", "")).strip().lower()
        level = item.get("level", 0)
        if name and isinstance(level, int) and not isinstance(level, bool):
            levels[name] = max(0, min(4, level))

    matched: List[Dict[str, Any]] = []
    missing: List[str] = []
    for req in required:
        key = req.strip().lower()
        if key in levels:
            matched.append({"name": req, "level": levels[key]})
        else:
            missing.append(req)

    if required:
        coverage = len(matched) / len(required)
        weighted = sum(item["level"] for item in matched) / (4 * len(required))
        match_score = round(0.6 * coverage + 0.4 * weighted, 4)
    else:
        match_score = 0.0
    return {
        "match_score": match_score,
        "matched_skills": matched,
        "missing_skills": missing,
    }


# ---------------------------------------------------------------------------
# 使用记录留痕（usage_event）
# ---------------------------------------------------------------------------
#
# D6-01：`UsageEventStore` 已迁至 `app/services/usage_events.py`，供 D4 下载留痕与
# D6 三事件埋点（register / resume_created / interview_completed）共用同一类与
# 同一实例；此处保留导入名，避免既有调用方（runtime / usage_service / 测试）改写。


# ---------------------------------------------------------------------------
# 定制简历（复用二/5 模板）
# ---------------------------------------------------------------------------

def build_custom_resume(
    job: Any,
    student: Dict[str, Any],
    profile: Dict[str, Any],
    existing_resume: Optional[Dict[str, Any]],
    score: Dict[str, Any],
) -> Dict[str, Any]:
    """组装一份针对企业的定制简历（模板化文字，不编造经历）。"""
    display_name = str(student.get("display_name", "同学"))
    company = str(getattr(job, "company_name", ""))
    position = str(getattr(job, "position_name", ""))
    title = f"{display_name} - {position}（{company}定制）"[:80]

    required = _required_skills(str(getattr(job, "jd_text", "")))
    matched_names = [item["name"] for item in score["matched_skills"]]
    matched_lower = {name.lower() for name in matched_names}

    # 技能来源：优先自评技能（带熟练度），无则用已有简历的技能，再无则匹配技能
    profile_skills = [
        str(item.get("skill_name", "")).strip()
        for item in profile.get("skills", [])
        if isinstance(item, dict) and str(item.get("skill_name", "")).strip()
    ]
    source_skills = "profile"
    if not profile_skills and existing_resume:
        profile_skills = [str(s) for s in existing_resume.get("skills", [])]
        source_skills = "resume" if profile_skills else "none"
    elif not profile_skills:
        source_skills = "none"

    # 匹配岗位要求的技能前置，其余按原名稳定排序
    front = [s for s in profile_skills if s.lower() in matched_lower]
    rest = sorted(
        (s for s in profile_skills if s.lower() not in matched_lower),
        key=lambda s: s.lower(),
    )
    skills = (front + rest)[:20]

    n_req = len(required)
    n_hit = len(score["matched_skills"])
    if profile_skills:
        summary = (
            f"具备 {('、'.join(skills[:6])) or '相关'} 等技能，"
            f"与目标岗位要求匹配 {n_hit}/{n_req} 项。"
        )
    else:
        summary = "暂无自评技能记录，建议补充技能自评后重新生成。"[:400]

    projects: List[Dict[str, str]] = []
    education = ""
    projects_from = "none"
    truncated = False
    if existing_resume:
        projects = [
            {
                "title": str(item.get("title", "")),
                "description": str(item.get("description", "")),
            }
            for item in existing_resume.get("projects", [])
            if isinstance(item, dict)
        ][:8]
        education = str(existing_resume.get("education", ""))[:120]
        projects_from = "resume"

    resume = {
        "title": title,
        "summary": summary[:400],
        "skills": skills,
        "projects": projects,
        "education": education,
    }

    # 页数约束（复用二/5 的估算）：超限时截断项目描述后重估，不返回 >1.5 页
    pages = estimate_pages(
        resume["title"], resume["summary"], resume["skills"],
        resume["projects"], resume["education"],
    )
    if pages > MAX_PAGE_LIMIT:
        for item in resume["projects"]:
            item["description"] = item["description"][:80]
            truncated = True
        pages = estimate_pages(
            resume["title"], resume["summary"], resume["skills"],
            resume["projects"], resume["education"],
        )
    html_text = render_html(
        resume["title"], resume["summary"], resume["skills"],
        resume["projects"], resume["education"],
    )
    return {
        "resume": resume,
        "html": html_text,
        "estimated_pages": pages,
        "template": "fixed_a4_single_page_v1",
        "match": {
            "match_score": score["match_score"],
            "matched_skills": score["matched_skills"],
            "missing_skills": score["missing_skills"],
            "export_authorized": bool(profile.get("export_authorized", False)),
        },
        "source": {
            "skills_from": source_skills,
            "projects_from": projects_from,
            "truncated": truncated,
        },
        "_required_skills": required,
    }


# ---------------------------------------------------------------------------
# 业务门面
# ---------------------------------------------------------------------------

class RecommendationService:
    def __init__(
        self,
        settings: Settings,
        auth: Any,
        jobs: Any,
        profile: Any,
        resumes: Any,
        events: Any = None,
        skills: Any = None,
    ) -> None:
        self._settings = settings
        # 只持有只读依赖，不持有整个 Runtime，避免循环引用与权限面扩大
        self._auth = auth
        self._jobs = jobs
        self._profile = profile
        self._resumes = resumes
        # FIX-REC-01：注入 SkillAnalyzer，按 (job_id, jd_hash) 缓存技能抽取结果
        self._skills = skills
        self._skills_cache: Dict[str, Tuple[str, List[str], str]] = {}
        # D6-01：由 build_runtime() 注入**共享实例**；单独构造时按需自建（测试兼容）
        self._events = events or UsageEventStore(settings.usage_events_file)

    @property
    def events(self) -> UsageEventStore:
        return self._events

    # --- 权限纵深防御（3.3；require() 依赖已在路由层收口）---

    def _assert_allowed(self, principal: Principal, perm: str) -> None:
        if principal is None or principal.anonymous or not principal.user_id:
            raise ApiError(ErrorCode.UNAUTHORIZED, "需要登录", 401)
        allowed = self._settings.recommend_allowed_roles or ("teacher",)
        if principal.role.value not in allowed:
            raise ApiError(
                ErrorCode.FORBIDDEN,
                f"当前角色无{perm}权限（范围待 Q6 确认）",
                403,
            )

    def _job_or_404(self, job_id: str) -> Any:
        job = self._jobs.get(job_id)
        if job is None:
            raise ApiError(ErrorCode.JOB_NOT_FOUND, "岗位不存在", 404)
        return job

    def _job_skills(self, job: Any) -> Tuple[List[str], str]:
        """FIX-REC-01：优先复用注入的 SkillAnalyzer（带 JD 哈希缓存），异常自动降级 Mock。"""
        jd_text = str(getattr(job, "jd_text", "") or "")
        jd_hash = hashlib.sha256(jd_text.encode("utf-8")).hexdigest()
        job_id = str(getattr(job, "job_id", "") or "")
        if job_id:
            cached = self._skills_cache.get(job_id)
            if cached and cached[0] == jd_hash:
                return list(cached[1]), cached[2]
        names: List[str] = []
        provider = "mock"
        if self._skills is not None and hasattr(self._skills, "_run_provider"):
            try:
                result = self._skills._run_provider(jd_text)
                names = _extract_skill_names(result.tags)
                provider = str(result.provider or "mock")
            except Exception:
                logger.info("recommend.skills_fallback reason=analyzer_error")
        if not names:
            mock_res = MockProvider().analyze(jd_text)
            names = _extract_skill_names(mock_res.tags)
            provider = "mock"
        if job_id:
            self._skills_cache[job_id] = (jd_hash, list(names), provider)
        return names, provider

    # --- 1. 推荐查询 ---

    def query(self, raw: Any, principal: Principal) -> Dict[str, Any]:
        self._assert_allowed(principal, "推荐查询")
        params = _validate_query(raw)
        job = self._job_or_404(params["job_id"])
        required, skill_provider = self._job_skills(job)

        profiles = self._profile.all_profiles()
        allowed_ids = params["student_ids"]
        candidates: List[Dict[str, Any]] = []
        for student in self._auth.list_students():
            uid = str(student["user_id"])
            if allowed_ids is not None and uid not in allowed_ids:
                continue
            profile = profiles.get(uid, {
                "skills": [], "export_authorized": False,
                "available_period": None,
            })
            detail = _score(required, profile)
            period_matched = periods_overlap(
                getattr(job, "internship_period", None),
                profile.get("available_period"),
            )
            if params["require_period_match"] and period_matched is not True:
                continue
            if (
                params["min_match_score"] is not None
                and detail["match_score"] < params["min_match_score"]
            ):
                continue
            candidates.append({
                "user_id": uid,
                "display_name": str(student.get("display_name", "")),
                "role": str(student.get("role", "student")),
                "match_score": detail["match_score"],
                "matched_skills": detail["matched_skills"],
                "missing_skills": detail["missing_skills"],
                "export_authorized": bool(profile.get("export_authorized", False)),
                "period_matched": period_matched,
            })
        candidates.sort(key=lambda item: (-item["match_score"], item["user_id"]))
        total = len(candidates)
        items = candidates[: params["limit"]]
        logger.info(
            "recommend.query job=%s required=%d total=%d returned=%d",
            params["job_id"][:12], len(required), total, len(items),
        )
        return {
            "job": {
                "job_id": job.job_id,
                "company_name": job.company_name,
                "position_name": job.position_name,
                "internship_period": job.internship_period,
            },
            "required_skills": required,
            "items": items,
            "total": total,
            "returned": len(items),
            "algorithm": {
                "name": ALGORITHM_NAME,
                "formula": ALGORITHM_FORMULA,
                "provider": skill_provider,
                "period_filter_applied": params["require_period_match"],
                "q8_pending": True,
            },
        }

    # --- 2. 定制简历 ---

    def _custom(self, job_id: str, student_id: str) -> Dict[str, Any]:
        job = self._job_or_404(job_id)
        student = self._auth.get_public(student_id)
        if student is None or student.get("role") != "student":
            raise ApiError(ErrorCode.JOB_NOT_FOUND, "学生不存在", 404)
        required, _ = self._job_skills(job)
        profile = self._profile.get_by_user_id(student_id)
        score = _score(required, profile)
        existing = self._resumes.latest_for_user(student_id)
        return build_custom_resume(job, student, profile, existing, score)

    def custom_resume(self, raw: Any, principal: Principal) -> Dict[str, Any]:
        self._assert_allowed(principal, "定制简历")
        job_id, student_id = _validate_custom_resume(raw)
        # P0-2：预览定制简历同样必须校验学生导出授权，避免绕过批量下载的授权闸门
        self._job_or_404(job_id)
        student = self._auth.get_public(student_id)
        if student is None or student.get("role") != "student":
            raise ApiError(ErrorCode.JOB_NOT_FOUND, "学生不存在", 404)
        profile = self._profile.get_by_user_id(student_id)
        if not bool(profile.get("export_authorized", False)):
            raise ApiError(
                ErrorCode.FORBIDDEN,
                "该学生未开启简历导出授权，无法预览定制简历",
                403,
            )
        result = self._custom(job_id, student_id)
        result.pop("_required_skills", None)
        logger.info("recommend.custom_resume job=%s", job_id[:12])
        return result

    # --- 3. 批量下载 ---

    def download(self, raw: Any, principal: Principal) -> Dict[str, Any]:
        self._assert_allowed(principal, "批量下载")
        limit = self._settings.recommend_download_limit
        job_id, ids = _validate_download(raw, limit)
        job = self._job_or_404(job_id)

        included: List[str] = []
        excluded: List[str] = []
        for uid in ids:
            profile = self._profile.get_by_user_id(uid)
            student = self._auth.get_public(uid)
            if student is None or student.get("role") != "student":
                excluded.append(uid)
                continue
            if not bool(profile.get("export_authorized", False)):
                excluded.append(uid)
                continue
            included.append(uid)

        if not included:
            raise ApiError(
                ErrorCode.NO_AUTHORIZED_STUDENT,
                "名单中无已授权导出的学生，请先在自评中开启 export_authorized",
                422,
            )

        html_files: Dict[str, str] = {}
        pdf_files: Dict[str, bytes] = {}
        summary_rows: List[List[str]] = []
        renderer = getattr(self._resumes, "_renderer", None)

        for uid in included:
            try:
                built = self._custom(job_id, uid)
            except ApiError as exc:
                # 定制失败（如岗位数据在打包期间被删除）不虚构内容，排除并如实记录
                logger.info("recommend.download_skip id=%s code=%s",
                            uid[:12], exc.code.value)
                excluded.append(uid)
                continue
            html_name = f"resume_{uid}.html"
            html_files[html_name] = built["html"]

            pdf_included = False
            if renderer is not None and hasattr(renderer, "render"):
                try:
                    pdf_bytes = renderer.render(built["html"])
                    if isinstance(pdf_bytes, (bytes, bytearray)) and pdf_bytes:
                        pdf_files[f"resume_{uid}.pdf"] = bytes(pdf_bytes)
                        pdf_included = True
                except Exception:
                    logger.info("recommend.download_pdf_fallback id=%s", uid[:12])

            student = self._auth.get_public(uid) or {}
            profile = self._profile.get_by_user_id(uid) or {}
            match = built.get("match", {})
            matched_str = " / ".join(
                f"{m['name']}(Lv.{m['level']})"
                for m in match.get("matched_skills", [])
                if isinstance(m, dict)
            )
            missing_str = " / ".join(str(s) for s in match.get("missing_skills", []))
            summary_rows.append([
                _csv_cell(student.get("display_name", "")),
                _csv_cell(uid),
                _csv_cell(match.get("match_score", 0)),
                _csv_cell(matched_str),
                _csv_cell(missing_str),
                _csv_cell(profile.get("available_period") or ""),
                _csv_cell("PDF+HTML" if pdf_included else "HTML"),
            ])

        included = [uid for uid in included if f"resume_{uid}.html" in html_files]
        if not included:
            raise ApiError(
                ErrorCode.NO_AUTHORIZED_STUDENT,
                "名单中无可用简历，请检查学生数据",
                422,
            )

        csv_buf = io.StringIO()
        writer = csv.writer(csv_buf)
        writer.writerow(["姓名", "用户ID", "匹配度", "已具备技能", "待补足技能", "可实习时间段", "打包格式"])
        writer.writerows(summary_rows)
        csv_name = "推荐汇总表.csv"
        csv_bytes = ("\ufeff" + csv_buf.getvalue()).encode("utf-8")

        now = int(time.time())
        event = {
            "event_id": "evt_" + secrets.token_hex(8),
            "event_type": "resume_batch_download",
            "actor_user_id": principal.user_id,
            "actor_role": principal.role.value,
            "job_id": job_id,
            "student_ids": list(included),
            "count": len(included),
            "excluded_student_ids": list(excluded),
            "created_at": now,
        }
        manifest = {
            "job": {
                "job_id": job_id,
                "company_name": job.company_name,
                "position_name": job.position_name,
            },
            "generated_at": now,
            "actor_role": principal.role.value,
            "included_student_ids": list(included),
            "excluded_student_ids": list(excluded),
            "count": len(included),
            "pdf_included_count": len(pdf_files),
            "pdf_fallback_count": len(included) - len(pdf_files),
            "content_type": "application/zip",
            "formats_included": ["html", "csv"] + (["pdf"] if pdf_files else []),
            "algorithm_q8_pending": True,
            "note": "含定制简历 HTML（保留兼容）、真实 A4 PDF（引擎不可用时仅 HTML）及 UTF-8 BOM 推荐汇总表.csv",
        }
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2))
            archive.writestr(csv_name, csv_bytes)
            for name, content in html_files.items():
                archive.writestr(name, content)
            for name, pdf_data in pdf_files.items():
                archive.writestr(name, pdf_data)
        zip_bytes = buffer.getvalue()
        with self._events.lock:
            self._events.put(event)
        logger.info(
            "recommend.download event=%s count=%d pdf=%d excluded=%d bytes=%d",
            event["event_id"][:12], len(included), len(pdf_files), len(excluded), len(zip_bytes),
        )
        all_files = (
            ["manifest.json", csv_name]
            + list(html_files.keys())
            + list(pdf_files.keys())
        )
        return {
            "filename": f"resumes_{job_id[:12]}_{time.strftime('%Y%m%d', time.localtime(now))}.zip",
            "content_base64": base64.b64encode(zip_bytes).decode("ascii"),
            "bytes": len(zip_bytes),
            "included_count": len(included),
            "pdf_included_count": len(pdf_files),
            "excluded_student_ids": list(excluded),
            "included_student_ids": list(included),
            "files": all_files,
            "usage_event": event,
        }
