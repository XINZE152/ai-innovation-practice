"""二/4 技能自评（D3-01）。

契约：docs/api/profile.md。需求来源：二/4（Page 1，P013）
「同学可以对自己已掌握的技能进行自我评价」。

- 字段：技能标签、熟练度（0–4 级）、数据来源标记（self_assessment / project_evidence / exam）。
- **本期只做自评**：`source` 恒为 `self_assessment`；`project_evidence` / `exam`
  仅为枚举预留，**题库测评依赖附录1，本期不纳入**（Q4 已裁决附录1 不进入验收承诺）。
- 存储复用 D2 的 JsonKVStore（backend/.data/profile.json），不建数据库。
- 权限：只读写本人档案，不接受客户端传入 user_id（3.3 资源归属）。
- **D4 新增（向后兼容）**：`export_authorized`（bool，默认 false）与
  `available_period`（str|null，Q8 临时口径）。二者供二/7 批量下载授权校验与
  时间区间筛选读取；旧数据缺失时按 false / null 处理。`all_profiles()` /
  `get_by_user_id()` 仅服务端内部调用（推荐服务已有 require() 权限收口），
  **不暴露 HTTP 接口**。
"""
from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from typing import Any, Dict, List, Optional

from app.config import Settings
from app.core.errors import ApiError, ErrorCode
from app.core.security import Principal
from app.services.db import MySQLDatabase
from app.services.storage import MySQLTableStore

logger = logging.getLogger("app.profile")

SKILL_NAME_MIN, SKILL_NAME_MAX = 1, 64
NOTE_MAX = 200
LEVEL_MIN, LEVEL_MAX = 0, 4
MAX_SKILLS_PER_USER = 50
# D4：可实习时间段（与 jobs.internship_period 同为 Q8 临时口径，长度上限一致）
PERIOD_MAX = 100
SOURCE_SELF = "self_assessment"
SOURCE_PROJECT = "project_evidence"
SOURCE_EXAM = "exam"
ALLOWED_SOURCES = (SOURCE_SELF, SOURCE_PROJECT, SOURCE_EXAM)
# 本期仅开放自评来源；其余来源保留枚举但拒绝写入
WRITABLE_SOURCES = (SOURCE_SELF,)


@dataclass(frozen=True)
class SkillEntry:
    skill_name: str
    level: int
    source: str
    note: Optional[str]
    updated_at: int

    def public(self) -> Dict[str, Any]:
        return {
            "skill_name": self.skill_name,
            "level": self.level,
            "source": self.source,
            "note": self.note,
            "updated_at": self.updated_at,
        }


def validate_skill_item(raw: Any) -> SkillEntry:
    """单条自评校验（3.1）：类型 / 长度 / 范围 / 枚举 / 业务规则。"""
    if not isinstance(raw, dict):
        raise ApiError(ErrorCode.INVALID_PARAM, "技能条目必须是对象", 422)
    name = str(raw.get("skill_name") or "").strip()
    if not (SKILL_NAME_MIN <= len(name) <= SKILL_NAME_MAX):
        raise ApiError(
            ErrorCode.INVALID_PARAM,
            f"技能标签长度须为 {SKILL_NAME_MIN}-{SKILL_NAME_MAX}",
            422,
        )
    if any(ord(ch) < 32 for ch in name):
        raise ApiError(ErrorCode.INVALID_PARAM, "技能标签不得含控制字符", 422)

    level = raw.get("level")
    if isinstance(level, bool) or not isinstance(level, int):
        raise ApiError(ErrorCode.INVALID_PARAM, "熟练度须为 0-4 的整数", 422)
    if not (LEVEL_MIN <= level <= LEVEL_MAX):
        raise ApiError(ErrorCode.INVALID_PARAM, "熟练度须为 0-4 的整数", 422)

    source = str(raw.get("source") or SOURCE_SELF)
    if source not in ALLOWED_SOURCES:
        raise ApiError(ErrorCode.INVALID_PARAM, "数据来源标记不合法", 422)
    if source not in WRITABLE_SOURCES:
        raise ApiError(
            ErrorCode.FORBIDDEN,
            "本期只支持自评来源（题库测评依赖附录1，本期不纳入）",
            403,
        )

    note_raw = raw.get("note")
    if note_raw is None or note_raw == "":
        note = None
    elif isinstance(note_raw, str) and len(note_raw.strip()) <= NOTE_MAX:
        note = note_raw.strip()
    else:
        raise ApiError(
            ErrorCode.INVALID_PARAM, f"备注长度不得超过 {NOTE_MAX}", 422
        )

    return SkillEntry(
        skill_name=name,
        level=level,
        source=source,
        note=note,
        updated_at=int(time.time()),
    )


def validate_export_flag(raw: Any) -> bool:
    """D4：导出授权必须是严格布尔，缺省 / None 视为 false（默认拒绝）。"""
    value = raw if raw is not None else False
    if not isinstance(value, bool):
        raise ApiError(ErrorCode.INVALID_PARAM, "export_authorized 须为布尔值", 422)
    return value


def validate_available_period(raw: Any) -> Optional[str]:
    """D4：可实习时间段（Q8 临时口径），长度与控制字符校验，空值归一为 None。"""
    if raw is None or raw == "":
        return None
    if not isinstance(raw, str):
        raise ApiError(ErrorCode.INVALID_PARAM, "available_period 须为字符串", 422)
    text = raw.strip()
    if len(text) > PERIOD_MAX:
        raise ApiError(
            ErrorCode.INVALID_PARAM,
            f"available_period 长度不得超过 {PERIOD_MAX}",
            422,
        )
    if any(ord(ch) < 32 and ch not in "\t\n\r" for ch in text):
        raise ApiError(ErrorCode.INVALID_PARAM, "available_period 不得含控制字符", 422)
    return text or None


class ProfileService:
    def __init__(
        self, settings: Settings, db: Optional[MySQLDatabase] = None
    ) -> None:
        self._settings = settings
        self._db = db or MySQLDatabase(settings)
        self._kv = MySQLTableStore(self._db, "profiles")
        self.lock = self._kv.lock

    def _assert_logged_in(self, principal: Principal) -> None:
        if principal is None or principal.anonymous or not principal.user_id:
            raise ApiError(ErrorCode.UNAUTHORIZED, "需要登录", 401)
        allowed = self._settings.student_feature_allowed_roles or ("student",)
        if principal.role.value not in allowed:
            raise ApiError(ErrorCode.FORBIDDEN, "当前角色无技能自评权限", 403)

    @staticmethod
    def _decode(raw: Dict[str, Any]) -> List[Dict[str, Any]]:
        items = raw.get("skills", [])
        return list(items) if isinstance(items, list) else []

    @staticmethod
    def _meta(raw: Optional[Dict[str, Any]]) -> Dict[str, Any]:
        """D4：归一读取自评的两个新增字段，兼容 D3 旧数据（缺失即默认值）。"""
        raw = raw or {}
        export = raw.get("export_authorized")
        period = raw.get("available_period")
        return {
            "user_id": str(raw.get("user_id", "")),
            "skills": ProfileService._decode(raw),
            "export_authorized": export if isinstance(export, bool) else False,
            "available_period": period if isinstance(period, str) else None,
            "updated_at": int(raw.get("updated_at", 0) or 0),
        }

    def put(self, raw: Any, principal: Principal) -> Dict[str, Any]:
        """覆盖式保存本人的技能自评列表（整表替换，幂等）。"""
        self._assert_logged_in(principal)
        if not isinstance(raw, dict):
            raise ApiError(ErrorCode.INVALID_PARAM, "请求体必须是 JSON 对象", 422)
        items = raw.get("skills")
        if not isinstance(items, list):
            raise ApiError(ErrorCode.INVALID_PARAM, "skills 必须是数组", 422)
        if len(items) > MAX_SKILLS_PER_USER:
            raise ApiError(
                ErrorCode.INVALID_PARAM,
                f"单次最多提交 {MAX_SKILLS_PER_USER} 条技能",
                422,
            )
        entries = [validate_skill_item(item) for item in items]
        names = [entry.skill_name.lower() for entry in entries]
        if len(names) != len(set(names)):
            raise ApiError(ErrorCode.INVALID_PARAM, "技能标签不可重复", 422)
        export_authorized = validate_export_flag(raw.get("export_authorized"))
        available_period = validate_available_period(raw.get("available_period"))

        payload = {
            "user_id": principal.user_id,
            "skills": [entry.public() for entry in entries],
            # D4：向后兼容的新增字段（旧请求不带时为默认 false / None）
            "export_authorized": export_authorized,
            "available_period": available_period,
            "updated_at": int(time.time()),
        }
        with self.lock:
            self._kv.put(principal.user_id, payload)
        logger.info(
            "profile.put user=%s count=%d export_authorized=%s",
            principal.user_id[:12], len(entries), export_authorized,
        )
        return {
            "user_id": principal.user_id,
            "skills": payload["skills"],
            "total": len(entries),
            "export_authorized": export_authorized,
            "available_period": available_period,
        }

    def get(self, principal: Principal) -> Dict[str, Any]:
        self._assert_logged_in(principal)
        with self.lock:
            raw = self._kv.get(principal.user_id)
        meta = self._meta(raw)
        meta["user_id"] = principal.user_id
        meta["total"] = len(meta["skills"])
        return meta

    # --- D4：服务端内部读取（推荐服务用，不暴露 HTTP）---

    def all_profiles(self) -> Dict[str, Dict[str, Any]]:
        """返回全部自评数据（user_id -> 归一结构），供二/7 推荐遍历。"""
        with self.lock:
            rows = self._kv.items()
        return {str(uid): self._meta(raw) for uid, raw in rows.items()}

    def get_by_user_id(self, user_id: str) -> Dict[str, Any]:
        """按 user_id 读取单个自评（无记录返回默认结构，不抛异常）。"""
        with self.lock:
            raw = self._kv.get(user_id)
        meta = self._meta(raw)
        meta["user_id"] = user_id
        return meta
