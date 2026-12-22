"""二/5 AI 简历（D3-01；RESUME-UI-01 结构化字段与魔方风格模板）。

契约：docs/api/resumes.md。需求来源：二/5（Page 1，P014）
「根据同学已经掌握的技能和项目经历，AI 自动生成简历，可供同学编辑。
要求简历整洁规范，一般不超过 A4 纸 1 页，最多 1.5 页」。

实现分层（2.4 第 6 条：自研仅覆盖固定模板渲染与页数实测，不造排版框架）：
- 数据层：ResumeRecord + 输入校验（纯标准库）；
- 模板层：固定 A4 单页 HTML + CSS（纯标准库字符串拼接，**不用 Jinja2**）；
- 页数实测：渲染前用「行数 + 字符宽度」估算（纯标准库），
  PDF 导出后从 PDF 字节中数 `/Type /Page` 得到**真实页数**；
- PDF 导出：`PlaywrightPdfRenderer`（Playwright + Chromium），引擎不可用时
  抛 `E_PDF_ENGINE_UNAVAILABLE`，不静默返回 HTML 冒充 PDF。

RESUME-UI-01（2026-12-21）：新增姓名/联系方式/照片/主题/结构化教育/实习/
自评等**可选**字段，旧记录（无这些字段）读取时给默认值，渲染降级到旧字段，
不静默重建、不要求数据迁移；模板标识仍为 `fixed_a4_single_page_v1`
（视觉升级但字段兼容，见契约 §9 变更记录）。

标注：「整洁规范」可测判据依赖 **T-02（Q8）** 书面确认；当前只保证
「固定模板 + 页数实测 ≤1.5 页」，不声称满足未定义的规范性判据。
"""
from __future__ import annotations

import base64
import binascii
import html
import logging
import re
import time
from dataclasses import dataclass
from typing import Any, Dict, List, Optional

from app.config import Settings
from app.core.errors import ApiError, ErrorCode
from app.core.security import Principal
from app.schemas.resumes import THEME_OPTIONS
from app.services.db import MySQLDatabase
from app.services.storage import MySQLTableStore
from app.services.usage_events import record_event

logger = logging.getLogger("app.resume")

RESUME_TITLE_MAX = 80
SUMMARY_MAX = 400
SKILL_MAX = 64
PROJECT_TITLE_MAX = 80
PROJECT_DESC_MAX = 300
PROJECT_PERIOD_MAX = 60
EDU_MAX = 120
MAX_SKILLS = 20
MAX_PROJECTS = 8
MAX_PAGE_LIMIT = 1.5
# RESUME-UI-01 新增字段上限
NAME_MAX = 40
PHONE_MAX = 40
EMAIL_MAX = 120
GITHUB_MAX = 200
SELF_REVIEW_MAX = 600
EDU_ITEM_SCHOOL_MAX = 80
EDU_ITEM_DEGREE_MAX = 40
EDU_ITEM_MAJOR_MAX = 60
EDU_ITEM_PERIOD_MAX = 60
EDU_ITEM_DESC_MAX = 300
INTERN_COMPANY_MAX = 80
INTERN_ROLE_MAX = 60
INTERN_PERIOD_MAX = 60
INTERN_DESC_MAX = 600
MAX_EDU_ITEMS = 6
MAX_INTERNSHIPS = 8
PHOTO_MAX_BYTES = 2 * 1024 * 1024
_PHOTO_RE = re.compile(
    r"^data:image/(png|jpeg|webp);base64,([A-Za-z0-9+/=]+)$"
)
_MAGIC = {
    "png": b"\x89PNG\r\n\x1a\n",
    "jpeg": b"\xff\xd8\xff",
    "webp": b"RIFF",
}
_THEME_COLORS = {
    "blue": "#2563eb", "teal": "#0d9488", "purple": "#7c3aed",
    "amber": "#d97706", "rose": "#e11d48", "gray": "#4b5563",
}

# A4 单页模板的**保守**容量（12mm 边距、10pt 正文、行高 1.45）：
# 40 行/页、每行约 50 个中文字；固定开销 30 行覆盖 h1 + 4 个 h2、
# 章节边框与列表 margin。该模型只用于渲染前的内容长度闸门，
# 真正的页数以 `count_pdf_pages()` 从 PDF 字节实测为准。
LINES_PER_PAGE = 40
CHARS_PER_LINE = 50
FIXED_LAYOUT_LINES = 30

_PAGE_TYPE_RE = re.compile(rb"/Type\s*/Page\b")


def _clean(value: Any, field: str, max_len: int, *, required: bool = True) -> str:
    text = str(value or "").strip()
    if required and not text:
        raise ApiError(ErrorCode.INVALID_PARAM, f"{field}不能为空", 422)
    if len(text) > max_len:
        raise ApiError(
            ErrorCode.INVALID_PARAM, f"{field}长度不得超过 {max_len}", 422
        )
    if any(ord(ch) < 32 and ch not in "\t\n\r" for ch in text):
        raise ApiError(ErrorCode.INVALID_PARAM, f"{field}不得含控制字符", 422)
    return text


def _clean_photo(value: Any) -> str:
    """校验头像 data URL：白名单 MIME + base64 解码 + 2MB 上限 + 魔数。

    只返回规范化后的 data URL；不记录任何图片内容（3.2 敏感信息）。
    """
    text = str(value or "").strip()
    if not text:
        return ""
    if len(text) > PHOTO_MAX_BYTES * 2:
        raise ApiError(ErrorCode.INVALID_PARAM, "头像文件过大（上限 2MB）", 422)
    match = _PHOTO_RE.match(text)
    if not match:
        raise ApiError(
            ErrorCode.INVALID_PARAM,
            "头像须为 image/png|jpeg|webp 的 data URL", 422,
        )
    mime, b64 = match.group(1), match.group(2)
    try:
        raw = base64.b64decode(b64, validate=True)
    except (binascii.Error, ValueError):
        raise ApiError(ErrorCode.INVALID_PARAM, "头像 base64 内容不合法", 422)
    if len(raw) > PHOTO_MAX_BYTES:
        raise ApiError(ErrorCode.INVALID_PARAM, "头像文件过大（上限 2MB）", 422)
    if not raw.startswith(_MAGIC[mime]):
        raise ApiError(ErrorCode.INVALID_PARAM, "头像内容与声明的类型不符", 422)
    return text


def _wrapped_lines(text: str) -> int:
    """按中英文宽度估算换行行数（纯标准库，不依赖字体度量）。"""
    total = 0
    for raw_line in text.split("\n"):
        width = sum(2 if ord(ch) > 127 else 1 for ch in raw_line)
        total += max(1, -(-width // (CHARS_PER_LINE * 2)))
    return total


@dataclass(frozen=True)
class ResumeRecord:
    resume_id: str
    user_id: str
    title: str
    summary: str
    skills: List[str]
    projects: List[Dict[str, str]]
    education: str
    created_at: int
    updated_at: int
    # RESUME-UI-01：以下字段均有默认值，旧记录兼容
    name: str = ""
    phone: str = ""
    email: str = ""
    github: str = ""
    photo: str = ""
    theme: str = "blue"
    education_items: List[Dict[str, str]] = None  # type: ignore[assignment]
    internships: List[Dict[str, str]] = None  # type: ignore[assignment]
    self_review: str = ""

    def public(self) -> Dict[str, Any]:
        return {
            "resume_id": self.resume_id,
            "user_id": self.user_id,
            "title": self.title,
            "summary": self.summary,
            "skills": list(self.skills),
            "projects": [dict(item) for item in self.projects],
            "education": self.education,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "name": self.name,
            "phone": self.phone,
            "email": self.email,
            "github": self.github,
            "photo": self.photo,
            "theme": self.theme,
            "education_items": [dict(item) for item in (self.education_items or [])],
            "internships": [dict(item) for item in (self.internships or [])],
            "self_review": self.self_review,
        }


def validate_resume_payload(raw: Any) -> Dict[str, Any]:
    """创建 / 编辑简历的入参校验（3.1）。新字段可选，缺省给默认值。"""
    if not isinstance(raw, dict):
        raise ApiError(ErrorCode.INVALID_PARAM, "请求体必须是 JSON 对象", 422)
    title = _clean(raw.get("title"), "简历标题", RESUME_TITLE_MAX)
    summary = _clean(raw.get("summary"), "个人简介", SUMMARY_MAX)

    skills_raw = raw.get("skills")
    if not isinstance(skills_raw, list) or len(skills_raw) > MAX_SKILLS:
        raise ApiError(
            ErrorCode.INVALID_PARAM, f"skills 须为数组且不超过 {MAX_SKILLS} 项", 422
        )
    skills = [
        _clean(item, "技能名称", SKILL_MAX) for item in skills_raw
    ]
    if len({item.lower() for item in skills}) != len(skills):
        raise ApiError(ErrorCode.INVALID_PARAM, "技能名称不可重复", 422)

    projects_raw = raw.get("projects")
    if projects_raw is None:
        projects_raw = []
    if not isinstance(projects_raw, list) or len(projects_raw) > MAX_PROJECTS:
        raise ApiError(
            ErrorCode.INVALID_PARAM, f"projects 须为数组且不超过 {MAX_PROJECTS} 项", 422
        )
    projects: List[Dict[str, str]] = []
    for item in projects_raw:
        if not isinstance(item, dict):
            raise ApiError(ErrorCode.INVALID_PARAM, "项目条目必须是对象", 422)
        projects.append(
            {
                "title": _clean(item.get("title"), "项目名称", PROJECT_TITLE_MAX),
                "description": _clean(
                    item.get("description"), "项目描述", PROJECT_DESC_MAX,
                    required=False,
                ),
                "period": _clean(
                    item.get("period"), "项目时间", PROJECT_PERIOD_MAX,
                    required=False,
                ),
            }
        )

    education = _clean(raw.get("education"), "教育经历", EDU_MAX, required=False)

    # RESUME-UI-01 结构化教育经历
    edu_raw = raw.get("education_items") or []
    if not isinstance(edu_raw, list) or len(edu_raw) > MAX_EDU_ITEMS:
        raise ApiError(
            ErrorCode.INVALID_PARAM,
            f"education_items 须为数组且不超过 {MAX_EDU_ITEMS} 项", 422,
        )
    education_items: List[Dict[str, str]] = []
    for item in edu_raw:
        if not isinstance(item, dict):
            raise ApiError(ErrorCode.INVALID_PARAM, "教育条目必须是对象", 422)
        education_items.append(
            {
                "school": _clean(item.get("school"), "学校名称", EDU_ITEM_SCHOOL_MAX),
                "degree": _clean(item.get("degree"), "学历", EDU_ITEM_DEGREE_MAX,
                                 required=False),
                "major": _clean(item.get("major"), "专业", EDU_ITEM_MAJOR_MAX,
                                required=False),
                "period": _clean(item.get("period"), "教育时间", EDU_ITEM_PERIOD_MAX,
                                 required=False),
                "description": _clean(item.get("description"), "学校简介",
                                      EDU_ITEM_DESC_MAX, required=False),
            }
        )

    # RESUME-UI-01 实习经历
    intern_raw = raw.get("internships") or []
    if not isinstance(intern_raw, list) or len(intern_raw) > MAX_INTERNSHIPS:
        raise ApiError(
            ErrorCode.INVALID_PARAM,
            f"internships 须为数组且不超过 {MAX_INTERNSHIPS} 项", 422,
        )
    internships: List[Dict[str, str]] = []
    for item in intern_raw:
        if not isinstance(item, dict):
            raise ApiError(ErrorCode.INVALID_PARAM, "实习条目必须是对象", 422)
        internships.append(
            {
                "company": _clean(item.get("company"), "公司名称", INTERN_COMPANY_MAX),
                "role": _clean(item.get("role"), "岗位名称", INTERN_ROLE_MAX,
                               required=False),
                "period": _clean(item.get("period"), "实习时间", INTERN_PERIOD_MAX,
                                 required=False),
                "description": _clean(item.get("description"), "实习描述",
                                      INTERN_DESC_MAX, required=False),
            }
        )

    theme = str(raw.get("theme") or "blue").strip().lower()
    if theme not in THEME_OPTIONS:
        raise ApiError(
            ErrorCode.INVALID_PARAM,
            "主题色须为 " + "/".join(THEME_OPTIONS), 422,
        )

    return {
        "title": title,
        "summary": summary,
        "skills": skills,
        "projects": projects,
        "education": education,
        "name": _clean(raw.get("name"), "姓名", NAME_MAX, required=False),
        "phone": _clean(raw.get("phone"), "电话", PHONE_MAX, required=False),
        "email": _clean(raw.get("email"), "邮箱", EMAIL_MAX, required=False),
        "github": _clean(raw.get("github"), "个人主页", GITHUB_MAX, required=False),
        "photo": _clean_photo(raw.get("photo")),
        "theme": theme,
        "education_items": education_items,
        "internships": internships,
        "self_review": _clean(raw.get("self_review"), "自我评价",
                              SELF_REVIEW_MAX, required=False),
    }


def render_html(title: str, summary: str, skills: List[str],
                projects: List[Dict[str, str]], education: str,
                *, name: str = "", phone: str = "", email: str = "",
                github: str = "", photo: str = "", theme: str = "blue",
                education_items: Optional[List[Dict[str, str]]] = None,
                internships: Optional[List[Dict[str, str]]] = None,
                self_review: str = "") -> str:
    """固定 A4 单页模板（纯 HTML + CSS，无模板引擎依赖）。

    魔方风格：顶部姓名 + 联系方式 + 头像，章节左侧色条 + 右侧时间；
    字段缺失时降级到旧字段，保证旧简历照常渲染。
    """
    esc = html.escape
    accent = _THEME_COLORS.get(theme, _THEME_COLORS["blue"])
    display_name = name or title

    contact_parts = [part for part in (phone, email, github) if part]
    contact_html = " ｜ ".join(esc(part) for part in contact_parts)
    photo_html = (
        f'<img class="photo" src="{esc(photo, quote=True)}" alt="头像">'
        if photo else ""
    )

    def section(title_text: str, body: str) -> str:
        if not body:
            return ""
        return (
            '<section class="sec">'
            f'<h2>{esc(title_text)}</h2>{body}</section>'
        )

    edu_list = education_items or []
    if edu_list:
        edu_body = "".join(
            '<div class="item">'
            '<div class="row"><strong>'
            + esc(item.get("school", "")) + '</strong><span class="period">'
            + esc(item.get("period", "")) + '</span></div>'
            + '<div class="meta">'
            + " · ".join(
                esc(x) for x in (item.get("degree", ""), item.get("major", ""))
                if x
            )
            + '</div>'
            + '<p>' + esc(item.get("description", "")).replace("\n", "<br>") + '</p>'
            + '</div>'
            for item in edu_list
        )
    else:
        edu_body = '<p class="muted">' + esc(education) + '</p>' if education else ""

    intern_list = internships or []
    intern_body = "".join(
        '<div class="item">'
        '<div class="row"><strong>'
        + esc(item.get("company", "")) + '</strong><span class="period">'
        + esc(item.get("period", "")) + '</span></div>'
        + '<div class="meta">' + esc(item.get("role", "")) + '</div>'
        + '<p>' + esc(item.get("description", "")).replace("\n", "<br>") + '</p>'
        + '</div>'
        for item in intern_list
    )

    project_body = "".join(
        '<div class="item">'
        '<div class="row"><strong>' + esc(item["title"]) + '</strong>'
        '<span class="period">' + esc(item.get("period", "")) + '</span></div>'
        '<p>' + esc(item.get("description", "")).replace("\n", "<br>") + '</p>'
        '</div>'
        for item in projects
    )

    skill_html = "".join(
        f'<span class="tag">{esc(skill)}</span>' for skill in skills
    )
    skill_body = f'<div class="tags">{skill_html}</div>' if skill_html else ""

    review_body = ("<p>" + esc(self_review).replace("\n", "<br>") + "</p>"
                   if self_review else "")

    return f"""<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8">
<title>{esc(title)}</title>
<style>
  @page {{ size: A4; margin: 10mm; }}
  * {{ box-sizing: border-box; }}
  body {{ --accent: {accent}; font-family: "Noto Sans CJK SC", "Microsoft YaHei", sans-serif;
         font-size: 9.5pt; line-height: 1.4; color: #1f2937; margin: 0; }}
  .header {{ display: flex; justify-content: space-between; align-items: flex-start;
             border-bottom: 2px solid var(--accent); padding-bottom: 2.5mm;
             margin-bottom: 3mm; }}
  .name {{ font-size: 17pt; font-weight: 700; color: var(--accent); letter-spacing: 1px; }}
  .contact {{ font-size: 8.5pt; color: #4b5563; margin-top: 1.5mm; }}
  .photo {{ width: 22mm; height: 29mm; object-fit: cover; border: 1px solid #d1d5db; }}
  .sec {{ margin-bottom: 2.5mm; }}
  h2 {{ font-size: 10.5pt; color: var(--accent); margin: 0 0 1.5mm;
        padding-left: 2.5mm; border-left: 3px solid var(--accent); }}
  p {{ margin: 0 0 1mm; white-space: pre-wrap; }}
  .item {{ margin-bottom: 1.6mm; page-break-inside: avoid; }}
  .row {{ display: flex; justify-content: space-between; align-items: baseline; }}
  .period {{ font-size: 8.5pt; color: #6b7280; }}
  .meta {{ font-size: 9pt; color: #4b5563; }}
  .tags {{ display: flex; flex-wrap: wrap; gap: 1mm; }}
  .tag {{ display: inline-block; border: 1px solid var(--accent); color: var(--accent);
          border-radius: 2px; padding: .3mm 1.8mm; font-size: 8.5pt; }}
  .summary-box {{ border-left: 3px solid var(--accent); padding-left: 2.5mm; }}
  .muted {{ color: #6b7280; }}
</style></head><body>
<div class="header">
  <div>
    <div class="name">{esc(display_name)}</div>
    <div class="contact">{contact_html}</div>
  </div>
  {photo_html}
</div>
{section('个人简介', '<div class="summary-box"><p>' + esc(summary).replace(chr(10), '<br>') + '</p></div>')}
{section('教育经历', edu_body)}
{section('实习经历', intern_body)}
{section('项目经历', project_body)}
{section('专业技能', skill_body)}
{section('自我评价', review_body)}
</body></html>"""


def estimate_pages(title: str, summary: str, skills: List[str],
                   projects: List[Dict[str, str]], education: str,
                   *, name: str = "", phone: str = "", email: str = "",
                   github: str = "", photo: str = "", theme: str = "blue",
                   education_items: Optional[List[Dict[str, str]]] = None,
                   internships: Optional[List[Dict[str, str]]] = None,
                   self_review: str = "") -> float:
    """渲染前的保守页数估算（纯标准库），用于内容长度约束。"""
    lines = FIXED_LAYOUT_LINES
    lines += _wrapped_lines(summary) + 2
    lines += (-(-len(skills) // 5) if skills else 0) + 2
    for item in projects:
        lines += _wrapped_lines(item["title"]) + _wrapped_lines(
            item.get("description", "")
        ) + 2
    lines += _wrapped_lines(education) + 1
    # RESUME-UI-01 新增字段计入行数
    lines += 2 if (name or phone or email or github or photo) else 0
    for item in (education_items or []):
        lines += _wrapped_lines(item.get("school", "")) + _wrapped_lines(
            item.get("description", "")
        ) + 2
    for item in (internships or []):
        lines += _wrapped_lines(item.get("company", "")) + _wrapped_lines(
            item.get("description", "")
        ) + 2
    lines += _wrapped_lines(self_review)
    return round(lines / LINES_PER_PAGE, 2)


def count_pdf_pages(pdf_bytes: bytes) -> int:
    """从真实 PDF 字节中数页（数 /Type /Page 对象，纯标准库）。"""
    return max(1, len(_PAGE_TYPE_RE.findall(pdf_bytes)))


class PlaywrightPdfRenderer:
    """PDF 导出：Playwright + Chromium（决策记录 §8.2，二选一已定）。"""

    name = "playwright"

    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    def available(self) -> bool:
        return self._settings.pdf_engine == "playwright"

    def render(self, html_text: str) -> bytes:
        if not self.available():
            raise ApiError(
                ErrorCode.PDF_ENGINE_UNAVAILABLE,
                "PDF 引擎未配置为 Playwright",
                503,
            )
        try:
            from playwright.sync_api import sync_playwright
        except ImportError as exc:
            raise ApiError(
                ErrorCode.PDF_ENGINE_UNAVAILABLE,
                "PDF 引擎未安装，导出暂时不可用",
                503,
            ) from exc
        try:
            with sync_playwright() as playwright:
                browser = playwright.chromium.launch(headless=True)
                try:
                    page = browser.new_page()
                    page.set_content(html_text, wait_until="load")
                    return page.pdf(format="A4", print_background=True,
                                    margin={"top": "0", "bottom": "0",
                                            "left": "0", "right": "0"})
                finally:
                    browser.close()
        except ApiError:
            raise
        except Exception as exc:
            logger.error("resume.pdf_render_failed")
            raise ApiError(
                ErrorCode.PDF_ENGINE_UNAVAILABLE,
                "PDF 渲染引擎暂时不可用，请稍后重试",
                503,
            ) from exc


class ResumeService:
    def __init__(
        self,
        settings: Settings,
        renderer: Any = None,
        events: Any = None,
        db: Optional[MySQLDatabase] = None,
    ) -> None:
        self._settings = settings
        self._db = db or MySQLDatabase(settings)
        self._kv = MySQLTableStore(self._db, "resumes")
        self.lock = self._kv.lock
        self._renderer = renderer or PlaywrightPdfRenderer(settings)
        # D6-01：Q5 三事件之一（resume_created）写入共享 UsageEventStore
        self._events = events

    def _assert_logged_in(self, principal: Principal) -> None:
        if principal is None or principal.anonymous or not principal.user_id:
            raise ApiError(ErrorCode.UNAUTHORIZED, "需要登录", 401)
        allowed = self._settings.student_feature_allowed_roles or ("student",)
        if principal.role.value not in allowed:
            raise ApiError(ErrorCode.FORBIDDEN, "当前角色无个人简历操作权限", 403)

    @staticmethod
    def _decode(raw: Dict[str, Any]) -> ResumeRecord:
        """读取旧记录时给新字段默认值（7.2 兼容旧文件，不静默重建）。"""
        return ResumeRecord(
            resume_id=str(raw["resume_id"]),
            user_id=str(raw["user_id"]),
            title=str(raw["title"]),
            summary=str(raw["summary"]),
            skills=list(raw.get("skills", [])),
            projects=[dict(item) for item in raw.get("projects", [])],
            education=str(raw.get("education", "")),
            created_at=int(raw["created_at"]),
            updated_at=int(raw["updated_at"]),
            name=str(raw.get("name", "")),
            phone=str(raw.get("phone", "")),
            email=str(raw.get("email", "")),
            github=str(raw.get("github", "")),
            photo=str(raw.get("photo", "")),
            theme=str(raw.get("theme", "blue") or "blue"),
            education_items=[dict(item) for item in raw.get("education_items", [])],
            internships=[dict(item) for item in raw.get("internships", [])],
            self_review=str(raw.get("self_review", "")),
        )

    def create(self, raw: Any, principal: Principal) -> Dict[str, Any]:
        self._assert_logged_in(principal)
        data = validate_resume_payload(raw)
        pages = estimate_pages(
            data["title"], data["summary"], data["skills"],
            data["projects"], data["education"],
            name=data["name"], phone=data["phone"], email=data["email"],
            github=data["github"], photo=data["photo"], theme=data["theme"],
            education_items=data["education_items"],
            internships=data["internships"], self_review=data["self_review"],
        )
        if pages > MAX_PAGE_LIMIT:
            raise ApiError(
                ErrorCode.RESUME_TOO_LONG,
                f"内容预计 {pages} 页，超过 A4 {MAX_PAGE_LIMIT} 页上限，请精简",
                422,
            )
        now = int(time.time())
        import secrets

        record = ResumeRecord(
            resume_id="res_" + secrets.token_hex(8),
            user_id=principal.user_id,
            created_at=now,
            updated_at=now,
            **data,
        )
        with self.lock:
            self._kv.put(record.resume_id, record.public())
        logger.info(
            "resume.create id=%s estimated_pages=%.2f",
            record.resume_id[:12], pages,
        )
        # D6-01：Q5 三事件之一；每创建一份简历写一条（多份简历多条），失败不阻断
        record_event(self._events, "resume_created", principal.user_id, "ok")
        return {"resume": record.public(), "estimated_pages": pages}

    def update(self, resume_id: str, raw: Any, principal: Principal) -> Dict[str, Any]:
        self._assert_logged_in(principal)
        with self.lock:
            existing = self._kv.get(resume_id)
        if existing is None:
            raise ApiError(ErrorCode.RESUME_NOT_FOUND, "简历不存在", 404)
        if existing.get("user_id") != principal.user_id:
            raise ApiError(ErrorCode.FORBIDDEN, "无权修改他人简历", 403)
        data = validate_resume_payload(raw)
        pages = estimate_pages(
            data["title"], data["summary"], data["skills"],
            data["projects"], data["education"],
            name=data["name"], phone=data["phone"], email=data["email"],
            github=data["github"], photo=data["photo"], theme=data["theme"],
            education_items=data["education_items"],
            internships=data["internships"], self_review=data["self_review"],
        )
        if pages > MAX_PAGE_LIMIT:
            raise ApiError(
                ErrorCode.RESUME_TOO_LONG,
                f"内容预计 {pages} 页，超过 A4 {MAX_PAGE_LIMIT} 页上限，请精简",
                422,
            )
        updated = ResumeRecord(
            resume_id=resume_id,
            user_id=principal.user_id,
            created_at=int(existing["created_at"]),
            updated_at=int(time.time()),
            **data,
        )
        with self.lock:
            self._kv.put(resume_id, updated.public())
        return {"resume": updated.public(), "estimated_pages": pages}

    def get(self, resume_id: str, principal: Principal) -> Dict[str, Any]:
        self._assert_logged_in(principal)
        with self.lock:
            raw = self._kv.get(resume_id)
        if raw is None:
            raise ApiError(ErrorCode.RESUME_NOT_FOUND, "简历不存在", 404)
        if raw.get("user_id") != principal.user_id:
            raise ApiError(ErrorCode.FORBIDDEN, "无权查看他人简历", 403)
        record = self._decode(raw)
        return {
            "resume": record.public(),
            "estimated_pages": estimate_pages(
                record.title, record.summary, record.skills,
                record.projects, record.education,
                name=record.name, phone=record.phone, email=record.email,
                github=record.github, photo=record.photo, theme=record.theme,
                education_items=record.education_items,
                internships=record.internships, self_review=record.self_review,
            ),
        }

    def render_html(self, resume_id: str, principal: Principal) -> Dict[str, Any]:
        """返回模板渲染结果（纯标准库，可作为 PDF 导出的输入）。"""
        data = self.get(resume_id, principal)
        record = data["resume"]
        html_text = render_html(
            record["title"], record["summary"], record["skills"],
            record["projects"], record["education"],
            name=record["name"], phone=record["phone"], email=record["email"],
            github=record["github"], photo=record["photo"], theme=record["theme"],
            education_items=record["education_items"],
            internships=record["internships"], self_review=record["self_review"],
        )
        return {
            "resume_id": resume_id,
            "html": html_text,
            "estimated_pages": data["estimated_pages"],
            "template": "fixed_a4_single_page_v1",
        }

    def list_mine(self, principal: Principal) -> Dict[str, Any]:
        """P1-2：列出当前登录学生本人的全部简历摘要（按更新时间倒序）。"""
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
            items.append({
                "resume_id": rec.resume_id,
                "title": rec.title,
                "name": rec.name,
                "skills": list(rec.skills),
                "theme": rec.theme,
                "created_at": rec.created_at,
                "updated_at": rec.updated_at,
            })
        return {"items": items, "total": len(items)}

    def latest_for_user(self, user_id: str) -> Optional[Dict[str, Any]]:
        """D4：服务端内部读取某学生的最新简历（定制简历的项目/教育来源）。

        仅供二/7 推荐服务调用（其权限已由 require(recommend:read) 收口，
        且批量下载逐份校验 export_authorized）；不暴露 HTTP、不越权读取他人
        账号属性。返回 None 表示该学生尚无简历，定制简历降级为空项目列表。
        """
        with self.lock:
            rows = [
                raw for raw in self._kv.items().values()
                if str(raw.get("user_id", "")) == user_id
            ]
        if not rows:
            return None
        rows.sort(key=lambda item: int(item.get("updated_at", 0) or 0), reverse=True)
        return self._decode(rows[0]).public()

    def export_pdf(self, resume_id: str, principal: Principal) -> Dict[str, Any]:
        """导出 A4 PDF，并从真实 PDF 字节实测页数（≤1.5 页才返回）。"""
        rendered = self.render_html(resume_id, principal)
        pdf_bytes = self._renderer.render(rendered["html"])
        pages = count_pdf_pages(pdf_bytes)
        logger.info("resume.export id=%s pdf_pages=%d", resume_id[:12], pages)
        if pages > MAX_PAGE_LIMIT:
            raise ApiError(
                ErrorCode.RESUME_TOO_LONG,
                f"实测 PDF {pages} 页，超过 A4 {MAX_PAGE_LIMIT} 页上限",
                422,
            )
        import base64 as _b64

        return {
            "resume_id": resume_id,
            "template": rendered["template"],
            "pdf_pages": pages,
            "page_limit": MAX_PAGE_LIMIT,
            "bytes": len(pdf_bytes),
            "content_base64": _b64.b64encode(pdf_bytes).decode("ascii"),
            "engine": self._renderer.name,
        }
