"""usage_event 导出（D5-01 / D6-01）。

契约：docs/api/usage.md。用途：Q5 证据三件套中「usage_event 导出」的后端支撑，
以及二/7 下载留痕事件的核查导出。

设计：
- 复用共享的 `UsageEventStore`（**同一个实例**，由 `build_runtime()` 创建后注入
  auth / resumes / interviews / recommendations / usage_export），避免多个
  JsonKVStore 实例指向同一文件时各自持有内存缓存、互相覆盖。
- 导出采用**严格列白名单投影**：只输出 event_id / event_type / user_id /
  timestamp / result 五列，绝不 dump 整条事件，因此即使事件里带有其它字段，
  也不会泄露音频、转写文本、简历正文、JD 原文、密钥或名单。
- CSV 用标准库 csv 正确转义，并对公式注入前缀（= + - @）做防护（3.1）。
- 权限：路由层 require(usage:export, allowed_roles) 收口，业务层再做匿名/越权
  纵深防御（3.3）。本期默认仅 teacher 可导出（企业/管理员角色待 T-02 Q6 确认）。

D6-01：Q5 三事件（register / resume_created / interview_completed）已在业务节点
接入（`docs/待完成事项.md` T-11 关闭）；`q5_three_events_recorded` 改为
「三事件类型齐全」才为 true，只出现其中一两类时仍为 false，不夸大证据完整度。
"""
from __future__ import annotations

import base64
import csv
import io
import logging
import time
from datetime import datetime, timezone
from typing import Any, Dict, List

from app.config import Settings
from app.core.errors import ApiError, ErrorCode
from app.core.security import Principal
from app.services.usage_events import Q5_EVENT_TYPES

logger = logging.getLogger("app.usage")

# 严格列白名单：只导出事件元数据，绝不导出音频/转写/简历正文/密钥/名单
CSV_COLUMNS = ("event_id", "event_type", "user_id", "timestamp", "result")
# CSV 公式注入前缀
_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def _cell(value: Any) -> str:
    """单列投影 + CSV 公式注入防护。"""
    text = "" if value is None else str(value)
    if text and text.startswith(_FORMULA_PREFIXES):
        text = "'" + text
    return text


def _iso_timestamp(raw: Any) -> str:
    """把 Unix 秒转为 ISO 8601 UTC；无法解析时返回空串（不编造时间）。"""
    try:
        seconds = int(raw)
        if seconds <= 0:
            return ""
        return datetime.fromtimestamp(seconds, timezone.utc).strftime(
            "%Y-%m-%dT%H:%M:%SZ"
        )
    except (TypeError, ValueError, OSError, OverflowError):
        return ""


def project_event(event: Dict[str, Any]) -> Dict[str, str]:
    """把一条事件严格投影为白名单 CSV 行（不含任何非白名单字段）。"""
    user_id = event.get("user_id") or event.get("actor_user_id") or ""
    result = event.get("result")
    if result is None:
        count = event.get("count")
        result = f"count={count}" if count is not None else "ok"
    return {
        "event_id": _cell(event.get("event_id")),
        "event_type": _cell(event.get("event_type")),
        "user_id": _cell(user_id),
        "timestamp": _cell(_iso_timestamp(event.get("created_at"))),
        "result": _cell(result),
    }


def build_csv(events: List[Dict[str, Any]]) -> str:
    """生成 CSV 文本（表头 + 按时间排序的数据行）。"""
    buffer = io.StringIO(newline="")
    writer = csv.DictWriter(buffer, fieldnames=list(CSV_COLUMNS), lineterminator="\r\n")
    writer.writeheader()
    ordered = sorted(
        events, key=lambda item: int(item.get("created_at", 0) or 0)
    )
    for event in ordered:
        writer.writerow(project_event(event))
    return buffer.getvalue()


class UsageExportService:
    def __init__(self, settings: Settings, event_store: Any, db: Any = None) -> None:
        self._settings = settings
        self._events = event_store
        self._db = db

    def _load_user_accounts(self) -> Dict[str, str]:
        if self._db is None:
            return {}
        try:
            with self._db.cursor() as cur:
                cur.execute("SELECT `user_id`, `account` FROM `users`")
                rows = cur.fetchall() or []
            return {str(r["user_id"]): str(r["account"]) for r in rows if r.get("user_id")}
        except Exception:  # noqa: BLE001
            return {}

    def _assert_allowed(self, principal: Principal) -> None:
        if principal is None or principal.anonymous or not principal.user_id:
            raise ApiError(ErrorCode.UNAUTHORIZED, "需要登录", 401)
        allowed = self._settings.usage_export_allowed_roles or ("teacher",)
        if principal.role.value not in allowed:
            raise ApiError(
                ErrorCode.FORBIDDEN,
                "当前角色无 usage_event 导出权限（范围待 Q6 确认）",
                403,
            )

    def export(self, principal: Principal) -> Dict[str, Any]:
        self._assert_allowed(principal)
        with self._events.lock:
            events: List[Dict[str, Any]] = self._events.events()
        csv_text = build_csv(events)
        csv_bytes = csv_text.encode("utf-8-sig")  # 带 BOM，便于 Excel 正确识别中文
        event_types = sorted(
            {str(item.get("event_type", "")) for item in events if item.get("event_type")}
        )
        logger.info(
            "usage.export actor=%s rows=%d bytes=%d",
            principal.user_id[:12], len(events), len(csv_bytes),
        )
        # D6-01：Q5 三事件**类型齐全**才为 true；只有一两类时仍如实为 false
        q5_recorded = all(item in event_types for item in Q5_EVENT_TYPES)
        user_accounts = self._load_user_accounts()
        return {
            "filename": "usage_events_" + time.strftime("%Y%m%d", time.gmtime()) + ".csv",
            "content_type": "text/csv; charset=utf-8",
            "content_base64": base64.b64encode(csv_bytes).decode("ascii"),
            "csv": csv_text,
            "row_count": len(events),
            "columns": list(CSV_COLUMNS),
            "event_types": event_types,
            "user_accounts": user_accounts,
            # 与 Q5 取证链的关系如实标注，不冒充已完成
            "q5_three_events_recorded": q5_recorded,
            "note": (
                "导出内容仅含事件元数据白名单（event_id/event_type/user_id/timestamp/result）；"
                "不含音频、转写、简历正文或密钥。Q5 三事件（register/resume_created/"
                "interview_completed）埋点已接入，按实际事件判断是否齐全；真人名单与"
                "知情同意书仍属 T-06（项目负责人）。"
            ),
        }
