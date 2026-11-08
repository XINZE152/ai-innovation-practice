"""二/5 AI 简历（D3-01）。

契约：docs/api/resumes.md。需求来源：二/5（Page 1，P014）
「根据同学已经掌握的技能和项目经历，AI 自动生成简历，可供同学编辑。
要求简历整洁规范，一般不超过 A4 纸 1 页，最多 1.5 页」。

实现分层（2.4 第 6 条：自研仅覆盖固定模板渲染与页数实测，不造排版框架）：
- 数据层：ResumeRecord + 输入校验（纯标准库）；
- 模板层：固定 A4 单页 HTML + CSS（纯标准库字符串拼接，**不用 Jinja2**，
  避免为一个变量替换引入模板引擎）；
- 页数实测：渲染前用「行数 + 字符宽度」估算（纯标准库），
  PDF 导出后从 PDF 字节中数 `/Type /Page` 得到**真实页数**；
- PDF 导出：`PlaywrightPdfRenderer`（Playwright + Chromium），引擎不可用时
  抛 `E_PDF_ENGINE_UNAVAILABLE`，不静默返回 HTML 冒充 PDF。

标注：「整洁规范」可测判据依赖 **T-02（Q8）** 书面确认；当前只保证
「固定模板 + 页数实测 ≤1.5 页」，不声称满足未定义的规范性判据。
"""
from __future__ import annotations

import html
import logging
import re
import time
from dataclasses import dataclass
from typing import Any, Dict, List, Optional

from app.config import Settings
from app.core.errors import ApiError, ErrorCode
from app.core.security import Principal
from app.services.storage import JsonKVStore
from app.services.usage_events import record_event

logger = logging.getLogger("app.resume")

RESUME_TITLE_MAX = 80
SUMMARY_MAX = 400
SKILL_MAX = 64
PROJECT_TITLE_MAX = 80
PROJECT_DESC_MAX = 300
EDU_MAX = 120
MAX_SKILLS = 20
MAX_PROJECTS = 8
MAX_PAGE_LIMIT = 1.5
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
        }


def validate_resume_payload(raw: Any) -> Dict[str, Any]:
    """创建 / 编辑简历的入参校验（3.1）。"""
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
            }
        )

    education = _clean(raw.get("education"), "教育经历", EDU_MAX, required=False)
    return {
        "title": title,
        "summary": summary,
        "skills": skills,
        "projects": projects,
        "education": education,
    }


def render_html(title: str, summary: str, skills: List[str],
                projects: List[Dict[str, str]], education: str) -> str:
    """固定 A4 单页模板（纯 HTML + CSS，无模板引擎依赖）。"""
    esc = html.escape
    skill_html = "".join(
        f'<span class="tag">{esc(skill)}</span>' for skill in skills
    )
    project_html = "".join(
        "<li><strong>" + esc(item["title"]) + "</strong><br>"
        + esc(item.get("description", "")).replace("\n", "<br>") + "</li>"
        for item in projects
    )
    return f"""<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8">
<title>{esc(title)}</title>
<style>
  @page {{ size: A4; margin: 12mm; }}
  * {{ box-sizing: border-box; }}
  body {{ font-family: "Noto Sans CJK SC", "Microsoft YaHei", sans-serif;
         font-size: 10pt; line-height: 1.45; color: #1a1a1a; margin: 0; }}
  h1 {{ font-size: 17pt; margin: 0 0 2mm; letter-spacing: .5px; }}
  h2 {{ font-size: 11pt; margin: 4mm 0 1.5mm; padding-bottom: 1mm;
        border-bottom: 1px solid #999; }}
  p {{ margin: 0 0 2mm; white-space: pre-wrap; }}
  ul {{ margin: 0 0 2mm; padding-left: 5mm; }}
  li {{ margin-bottom: 1.5mm; }}
  .tag {{ display: inline-block; border: 1px solid #bbb; border-radius: 2px;
          padding: .4mm 2mm; margin: 0 1.5mm 1.5mm 0; font-size: 9pt; }}
  .muted {{ color: #555; }}
</style></head><body>
<h1>{esc(title)}</h1>
<h2>个人简介</h2><p>{esc(summary).replace(chr(10), '<br>')}</p>
<h2>技能</h2><div>{skill_html}</div>
<h2>项目经历</h2><ul>{project_html}</ul>
<h2>教育经历</h2><p class="muted">{esc(education) or '未填写'}</p>
</body></html>"""


def estimate_pages(title: str, summary: str, skills: List[str],
                   projects: List[Dict[str, str]], education: str) -> float:
    """渲染前的保守页数估算（纯标准库），用于内容长度约束。"""
    lines = FIXED_LAYOUT_LINES
    lines += _wrapped_lines(summary) + 2
    lines += (-(-len(skills) // 5) if skills else 0) + 2
    for item in projects:
        lines += _wrapped_lines(item["title"]) + _wrapped_lines(
            item.get("description", "")
        ) + 2
    lines += _wrapped_lines(education) + 1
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
    def __init__(self, settings: Settings, renderer: Any = None,
                 events: Any = None) -> None:
        self._settings = settings
        self._kv = JsonKVStore(settings.resumes_file, "resumes")
        self.lock = self._kv.lock
        self._renderer = renderer or PlaywrightPdfRenderer(settings)
        # D6-01：Q5 三事件之一（resume_created）写入共享 UsageEventStore
        self._events = events

    @staticmethod
    def _assert_logged_in(principal: Principal) -> None:
        if principal is None or principal.anonymous or not principal.user_id:
            raise ApiError(ErrorCode.UNAUTHORIZED, "需要登录", 401)

    @staticmethod
    def _decode(raw: Dict[str, Any]) -> ResumeRecord:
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
        )

    def create(self, raw: Any, principal: Principal) -> Dict[str, Any]:
        self._assert_logged_in(principal)
        data = validate_resume_payload(raw)
        pages = estimate_pages(
            data["title"], data["summary"], data["skills"],
            data["projects"], data["education"],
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
            ),
        }

    def render_html(self, resume_id: str, principal: Principal) -> Dict[str, Any]:
        """返回模板渲染结果（纯标准库，可作为 PDF 导出的输入）。"""
        data = self.get(resume_id, principal)
        record = data["resume"]
        html_text = render_html(
            record["title"], record["summary"], record["skills"],
            record["projects"], record["education"],
        )
        return {
            "resume_id": resume_id,
            "html": html_text,
            "estimated_pages": data["estimated_pages"],
            "template": "fixed_a4_single_page_v1",
        }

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
        import base64

        return {
            "resume_id": resume_id,
            "template": rendered["template"],
            "pdf_pages": pages,
            "page_limit": MAX_PAGE_LIMIT,
            "bytes": len(pdf_bytes),
            "content_base64": base64.b64encode(pdf_bytes).decode("ascii"),
            "engine": self._renderer.name,
        }
