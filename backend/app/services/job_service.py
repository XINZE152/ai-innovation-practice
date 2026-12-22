"""R-02 企业需求录入（D2-01）。

契约：docs/api/jobs.md。需求来源：二/2（Page 1，P011）
「录入企业人才需求信息，老师、在校生、已毕业校友均可录入」。

- 三类角色均可录入；角色范围由 JOB_CREATE_ALLOWED_ROLES 配置（空 = 三类均可），
  校友身份认定与账号口径依赖 T-02（Q6）确认，与 R-01 的注册范围配置保持一致。
- internship_period 是二/7「时间要求」的临时口径，依赖 T-02（Q8）确认。
- 存储复用 D2 的 JSON 持久化（backend/.data/jobs.json），不建数据库/ORM/迁移。
- 日志不打印 JD 原文、令牌或账号信息（3.2）。
"""
from __future__ import annotations

import hashlib
import logging
import secrets
import time
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

from app.config import Settings
from app.core.errors import ApiError, ErrorCode
from app.core.security import Principal
from app.services.db import MySQLDatabase
from app.services.storage import MySQLTableStore, StorageCorruptedError

logger = logging.getLogger("app.jobs")

COMPANY_MIN, COMPANY_MAX = 2, 100
POSITION_MIN, POSITION_MAX = 2, 100
JD_MIN, JD_MAX = 30, 20_000
PERIOD_MAX = 100


@dataclass(frozen=True)
class JobRecord:
    job_id: str
    company_name: str
    position_name: str
    jd_text: str
    internship_period: Optional[str]
    creator_user_id: str
    creator_role: str
    created_at: int

    def public(self) -> Dict[str, Any]:
        return {
            "job_id": self.job_id,
            "company_name": self.company_name,
            "position_name": self.position_name,
            "jd_text": self.jd_text,
            "internship_period": self.internship_period,
            "creator_user_id": self.creator_user_id,
            "creator_role": self.creator_role,
            "created_at": self.created_at,
        }

    def encode(self) -> Dict[str, Any]:
        return self.public()


def _clean(value: Any, field: str, min_len: int, max_len: int) -> str:
    text = str(value or "").strip()
    if not (min_len <= len(text) <= max_len):
        raise ApiError(
            ErrorCode.INVALID_PARAM,
            f"{field}长度须为 {min_len}-{max_len}",
            422,
        )
    if any(ord(ch) < 32 and ch not in "\t\n\r" for ch in text):
        raise ApiError(ErrorCode.INVALID_PARAM, f"{field}不得包含控制字符", 422)
    return text


def validate_job_payload(raw: Any) -> Tuple[str, str, str, Optional[str]]:
    """创建岗位入参校验（3.1）。失败抛统一 422。"""
    if not isinstance(raw, dict):
        raise ApiError(ErrorCode.INVALID_PARAM, "请求体必须是 JSON 对象", 422)
    company = _clean(raw.get("company_name"), "企业名", COMPANY_MIN, COMPANY_MAX)
    position = _clean(raw.get("position_name"), "岗位名", POSITION_MIN, POSITION_MAX)
    jd_text = str(raw.get("jd_text") or "").strip()
    if not (JD_MIN <= len(jd_text) <= JD_MAX):
        raise ApiError(
            ErrorCode.INVALID_PARAM, f"JD 原文长度须为 {JD_MIN}-{JD_MAX}", 422
        )
    period_raw = raw.get("internship_period")
    period = (
        None
        if period_raw is None or period_raw == ""
        else _clean(period_raw, "可实习时间段", 1, PERIOD_MAX)
    )
    return company, position, jd_text, period


def _dedup_key(creator_id: str, company: str, position: str) -> str:
    """同批次去重键：同一录入人 + 同一企业名 + 同一岗位名（大小写/空白归一）。"""
    normalized = "|".join(
        [creator_id, company.strip().lower(), position.strip().lower()]
    )
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


class JobStore:
    """岗位仓库：MySQL `jobs` 表持久化（MYSQL-MIGRATION-01）。"""

    COLLECTION = "jobs"

    def __init__(self, db: MySQLDatabase) -> None:
        self._kv = MySQLTableStore(db, self.COLLECTION)
        self.lock = self._kv.lock
        self._by_id: Dict[str, JobRecord] = {}
        self._dedup: Dict[str, str] = {}
        for _, raw in self._kv.items().items():
            self._index(self._decode(raw))

    @staticmethod
    def _decode(raw: Dict[str, Any]) -> JobRecord:
        try:
            return JobRecord(
                job_id=str(raw["job_id"]),
                company_name=str(raw["company_name"]),
                position_name=str(raw["position_name"]),
                jd_text=str(raw["jd_text"]),
                internship_period=raw.get("internship_period"),
                creator_user_id=str(raw["creator_user_id"]),
                creator_role=str(raw["creator_role"]),
                created_at=int(raw["created_at"]),
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise StorageCorruptedError("岗位记录不合法，拒绝启动") from exc

    def _index(self, record: JobRecord) -> None:
        self._by_id[record.job_id] = record
        self._dedup[
            _dedup_key(
                record.creator_user_id, record.company_name, record.position_name
            )
        ] = record.job_id

    def has_duplicate(self, key: str) -> bool:
        with self.lock:
            return key in self._dedup

    def get(self, job_id: str) -> Optional[JobRecord]:
        with self.lock:
            return self._by_id.get(job_id)

    def by_creator(self, creator_id: str) -> List[JobRecord]:
        with self.lock:
            records = [
                record
                for record in self._by_id.values()
                if record.creator_user_id == creator_id
            ]
        return sorted(records, key=lambda item: item.created_at, reverse=True)

    def all(self) -> List[JobRecord]:
        with self.lock:
            records = list(self._by_id.values())
        return sorted(records, key=lambda item: item.created_at, reverse=True)

    def insert(self, record: JobRecord) -> None:
        with self.lock:
            self._index(record)
            self._kv.put(record.job_id, record.encode())


class JobService:
    def __init__(
        self, settings: Settings, db: Optional[MySQLDatabase] = None
    ) -> None:
        self._settings = settings
        self._db = db or MySQLDatabase(settings)
        self._store = JobStore(self._db)

    @property
    def store(self) -> JobStore:
        return self._store

    def get(self, job_id: str) -> Optional[JobRecord]:
        return self._store.get(job_id)

    def _assert_principal(self, principal: Principal, for_create: bool) -> None:
        """纵深防御：即使绕过 require() 依赖，业务层仍拒绝匿名/越权调用。"""
        if principal is None or principal.anonymous or not principal.user_id:
            raise ApiError(ErrorCode.UNAUTHORIZED, "需要登录", 401)
        if for_create:
            allowed = self._settings.job_create_allowed_roles
            if allowed and principal.role.value not in allowed:
                raise ApiError(
                    ErrorCode.FORBIDDEN,
                    "当前角色不允许录入企业需求（范围待 Q6 确认）",
                    403,
                )

    def create(self, raw: Any, principal: Principal) -> Dict[str, Any]:
        self._assert_principal(principal, for_create=True)
        company, position, jd_text, period = validate_job_payload(raw)
        key = _dedup_key(principal.user_id, company, position)
        with self._store.lock:
            if self._store.has_duplicate(key):
                raise ApiError(
                    ErrorCode.JOB_ALREADY_EXISTS,
                    "该企业该岗位已由本人录入",
                    409,
                )
            record = JobRecord(
                job_id="job_" + secrets.token_hex(8),
                company_name=company,
                position_name=position,
                jd_text=jd_text,
                internship_period=period,
                creator_user_id=principal.user_id,
                creator_role=principal.role.value,
                created_at=int(time.time()),
            )
            self._store.insert(record)
        logger.info("job.create job_id=%s role=%s", record.job_id[:12], principal.role.value)
        return {"job": record.public()}

    def mine(self, principal: Principal) -> Dict[str, Any]:
        self._assert_principal(principal, for_create=False)
        records = self._store.by_creator(principal.user_id)
        return {"items": [record.public() for record in records], "total": len(records)}

    def list_all(self, principal: Principal) -> Dict[str, Any]:
        """P0-4：公共岗位池，供师生与校友浏览以及教师推荐看板选用全站岗位。"""
        self._assert_principal(principal, for_create=False)
        records = self._store.all()
        return {"items": [record.public() for record in records], "total": len(records)}
