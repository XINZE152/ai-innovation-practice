"""MySQL 8.0 规范化表存储适配器（MYSQL-MIGRATION-01）。

将 6 张规范化业务表（users / jobs / profiles / resumes / interviews / usage_events）
封装为统一的 `MySQLTableStore` 接口（`get` / `items` / `put` / `delete`），全部使用
PyMySQL 参数化 SQL，杜绝 SQL 注入并保证每个实体核心字段均以真实 SQL 列落库。
"""
from __future__ import annotations

import json
import time
from typing import Any, Dict, List, Optional

from app.services.db import MySQLDatabase, StorageCorruptedError, StorageError


def _dumps_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False)


def _loads_json(value: Any, default: Any) -> Any:
    if value is None:
        return default
    if isinstance(value, (dict, list)):
        return value
    if isinstance(value, (bytes, bytearray)):
        value = value.decode("utf-8")
    try:
        return json.loads(str(value))
    except (TypeError, ValueError, json.JSONDecodeError) as exc:
        raise StorageCorruptedError("MySQL JSON 列内容不合法") from exc


def _row_to_dict(table: str, row: Dict[str, Any]) -> Dict[str, Any]:
    if table == "users":
        extra = _loads_json(row.get("extra_json"), {})
        out: Dict[str, Any] = dict(extra) if isinstance(extra, dict) else {}
        out.update(
            {
                "user_id": str(row["user_id"]),
                "account": str(row["account"]),
                "password_hash": str(row["password_hash"]),
                "display_name": str(row["display_name"]),
                "role": str(row["role"]),
                "email": row.get("email"),
                "grade": row.get("grade"),
                "created_at": int(row["created_at"]),
            }
        )
        return out

    if table == "jobs":
        extra = _loads_json(row.get("extra_json"), {})
        out = dict(extra) if isinstance(extra, dict) else {}
        out.update(
            {
                "job_id": str(row["job_id"]),
                "creator_user_id": str(row["creator_user_id"]),
                "creator_role": str(row["creator_role"]),
                "company_name": str(row["company_name"]),
                "position_name": str(row["position_name"]),
                "jd_text": str(row["jd_text"]),
                "internship_period": row.get("internship_period"),
                "created_at": int(row["created_at"]),
            }
        )
        return out

    if table == "profiles":
        return {
            "user_id": str(row["user_id"]),
            "export_authorized": bool(row.get("export_authorized", 0)),
            "available_period": row.get("available_period"),
            "skills": _loads_json(row.get("skills_json"), []),
            "updated_at": int(row.get("updated_at") or 0),
        }

    if table == "resumes":
        return {
            "resume_id": str(row["resume_id"]),
            "user_id": str(row["user_id"]),
            "title": str(row["title"]),
            "name": str(row.get("name") or ""),
            "phone": str(row.get("phone") or ""),
            "email": str(row.get("email") or ""),
            "github": str(row.get("github") or ""),
            "summary": str(row.get("summary") or ""),
            "education": str(row.get("education") or ""),
            "self_review": str(row.get("self_review") or ""),
            "theme": str(row.get("theme") or "blue"),
            "photo": str(row.get("photo_data") or ""),
            "skills": _loads_json(row.get("skills_json"), []),
            "projects": _loads_json(row.get("projects_json"), []),
            "education_items": _loads_json(row.get("education_items_json"), []),
            "internships": _loads_json(row.get("internships_json"), []),
            "created_at": int(row.get("created_at") or 0),
            "updated_at": int(row.get("updated_at") or 0),
        }

    if table == "interviews":
        return {
            "interview_id": str(row["interview_id"]),
            "user_id": str(row["user_id"]),
            "resume_id": row.get("resume_id"),
            "mode": str(row.get("mode") or "voice"),
            "state": str(row["state"]),
            "round": int(row.get("round") or 0),
            "questions": _loads_json(row.get("questions_json"), []),
            "answers": _loads_json(row.get("answers_json"), []),
            "audit_metadata": _loads_json(row.get("audit_metadata_json"), []),
            "report": _loads_json(row.get("report_json"), None),
            "created_at": int(row.get("created_at") or 0),
            "updated_at": int(row.get("updated_at") or 0),
        }

    if table == "usage_events":
        extra = _loads_json(row.get("extra_json"), {})
        out = dict(extra) if isinstance(extra, dict) else {}
        out.update(
            {
                "event_id": str(row["event_id"]),
                "event_type": str(row["event_type"]),
                "user_id": str(row["user_id"]),
                "created_at": int(row.get("created_at") or 0),
                "result": str(row.get("result") or "ok"),
            }
        )
        return out

    raise StorageError(f"未知数据表：{table}")


_PK_COLUMN: Dict[str, str] = {
    "users": "user_id",
    "jobs": "job_id",
    "profiles": "user_id",
    "resumes": "resume_id",
    "interviews": "interview_id",
    "usage_events": "event_id",
}


class MySQLTableStore:
    """单表 MySQL 持久化适配器：对外提供与原键值存储一致的 get / items / put 契约。"""

    def __init__(self, db: MySQLDatabase, table: str) -> None:
        if table not in _PK_COLUMN:
            raise StorageError(f"不支持的表名：{table}")
        self._db = db
        self._table = table
        self._pk = _PK_COLUMN[table]
        self.lock = db.lock

    @property
    def db(self) -> MySQLDatabase:
        return self._db

    def get(self, key: str) -> Optional[Dict[str, Any]]:
        sql = f"SELECT * FROM `{self._table}` WHERE `{self._pk}` = %s LIMIT 1"
        with self._db.cursor() as cur:
            cur.execute(sql, (str(key),))
            row = cur.fetchone()
        return _row_to_dict(self._table, row) if row is not None else None

    def items(self) -> Dict[str, Dict[str, Any]]:
        sql = f"SELECT * FROM `{self._table}`"
        with self._db.cursor() as cur:
            cur.execute(sql)
            rows = cur.fetchall()
        result: Dict[str, Dict[str, Any]] = {}
        for row in rows:
            item = _row_to_dict(self._table, row)
            result[str(item[self._pk])] = item
        return result

    def delete(self, key: str) -> None:
        sql = f"DELETE FROM `{self._table}` WHERE `{self._pk}` = %s"
        with self._db.cursor(commit=True) as cur:
            cur.execute(sql, (str(key),))

    def put(self, key: str, value: Dict[str, Any]) -> None:
        now = int(time.time())
        t = self._table
        if t == "users":
            known = {
                "user_id", "account", "password_hash", "display_name",
                "role", "email", "grade", "created_at",
            }
            extra = {k: v for k, v in value.items() if k not in known}
            sql = (
                "INSERT INTO `users` "
                "(`user_id`, `account`, `password_hash`, `display_name`, `role`, `email`, `grade`, `created_at`, `extra_json`) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s) "
                "ON DUPLICATE KEY UPDATE "
                "`account`=VALUES(`account`), `password_hash`=VALUES(`password_hash`), "
                "`display_name`=VALUES(`display_name`), `role`=VALUES(`role`), "
                "`email`=VALUES(`email`), `grade`=VALUES(`grade`), `extra_json`=VALUES(`extra_json`)"
            )
            params = (
                str(value.get("user_id") or key),
                str(value["account"]),
                str(value["password_hash"]),
                str(value["display_name"]),
                str(value["role"]),
                value.get("email"),
                value.get("grade"),
                int(value.get("created_at") or now),
                _dumps_json(extra) if extra else None,
            )
        elif t == "jobs":
            known = {
                "job_id", "creator_user_id", "creator_role", "company_name",
                "position_name", "jd_text", "internship_period", "created_at",
            }
            extra = {k: v for k, v in value.items() if k not in known}
            sql = (
                "INSERT INTO `jobs` "
                "(`job_id`, `creator_user_id`, `creator_role`, `company_name`, `position_name`, `jd_text`, `internship_period`, `created_at`, `extra_json`) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s) "
                "ON DUPLICATE KEY UPDATE "
                "`company_name`=VALUES(`company_name`), `position_name`=VALUES(`position_name`), "
                "`jd_text`=VALUES(`jd_text`), `internship_period`=VALUES(`internship_period`), `extra_json`=VALUES(`extra_json`)"
            )
            params = (
                str(value.get("job_id") or key),
                str(value["creator_user_id"]),
                str(value["creator_role"]),
                str(value["company_name"]),
                str(value["position_name"]),
                str(value["jd_text"]),
                value.get("internship_period"),
                int(value.get("created_at") or now),
                _dumps_json(extra) if extra else None,
            )
        elif t == "profiles":
            sql = (
                "INSERT INTO `profiles` "
                "(`user_id`, `export_authorized`, `available_period`, `skills_json`, `updated_at`) "
                "VALUES (%s, %s, %s, %s, %s) "
                "ON DUPLICATE KEY UPDATE "
                "`export_authorized`=VALUES(`export_authorized`), "
                "`available_period`=VALUES(`available_period`), "
                "`skills_json`=VALUES(`skills_json`), `updated_at`=VALUES(`updated_at`)"
            )
            params = (
                str(value.get("user_id") or key),
                1 if bool(value.get("export_authorized", False)) else 0,
                value.get("available_period"),
                _dumps_json(value.get("skills") or []),
                int(value.get("updated_at") or now),
            )
        elif t == "resumes":
            sql = (
                "INSERT INTO `resumes` "
                "(`resume_id`, `user_id`, `title`, `name`, `phone`, `email`, `github`, "
                "`summary`, `education`, `self_review`, `theme`, `photo_data`, "
                "`skills_json`, `projects_json`, `education_items_json`, `internships_json`, "
                "`created_at`, `updated_at`) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) "
                "ON DUPLICATE KEY UPDATE "
                "`title`=VALUES(`title`), `name`=VALUES(`name`), `phone`=VALUES(`phone`), "
                "`email`=VALUES(`email`), `github`=VALUES(`github`), `summary`=VALUES(`summary`), "
                "`education`=VALUES(`education`), `self_review`=VALUES(`self_review`), "
                "`theme`=VALUES(`theme`), `photo_data`=VALUES(`photo_data`), "
                "`skills_json`=VALUES(`skills_json`), `projects_json`=VALUES(`projects_json`), "
                "`education_items_json`=VALUES(`education_items_json`), `internships_json`=VALUES(`internships_json`), "
                "`updated_at`=VALUES(`updated_at`)"
            )
            params = (
                str(value.get("resume_id") or key),
                str(value["user_id"]),
                str(value.get("title") or ""),
                str(value.get("name") or ""),
                str(value.get("phone") or ""),
                str(value.get("email") or ""),
                str(value.get("github") or ""),
                str(value.get("summary") or ""),
                str(value.get("education") or ""),
                str(value.get("self_review") or ""),
                str(value.get("theme") or "blue"),
                str(value.get("photo") or value.get("photo_data") or ""),
                _dumps_json(value.get("skills") or []),
                _dumps_json(value.get("projects") or []),
                _dumps_json(value.get("education_items") or []),
                _dumps_json(value.get("internships") or []),
                int(value.get("created_at") or now),
                int(value.get("updated_at") or now),
            )
        elif t == "interviews":
            sql = (
                "INSERT INTO `interviews` "
                "(`interview_id`, `user_id`, `resume_id`, `mode`, `state`, `round`, "
                "`questions_json`, `answers_json`, `audit_metadata_json`, `report_json`, "
                "`created_at`, `updated_at`) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) "
                "ON DUPLICATE KEY UPDATE "
                "`resume_id`=VALUES(`resume_id`), `mode`=VALUES(`mode`), `state`=VALUES(`state`), "
                "`round`=VALUES(`round`), `questions_json`=VALUES(`questions_json`), "
                "`answers_json`=VALUES(`answers_json`), `audit_metadata_json`=VALUES(`audit_metadata_json`), "
                "`report_json`=VALUES(`report_json`), `updated_at`=VALUES(`updated_at`)"
            )
            params = (
                str(value.get("interview_id") or key),
                str(value["user_id"]),
                value.get("resume_id"),
                str(value.get("mode") or "voice"),
                str(value["state"]),
                int(value.get("round") or 0),
                _dumps_json(value.get("questions") or []),
                _dumps_json(value.get("answers") or []),
                _dumps_json(value.get("audit_metadata") or []),
                _dumps_json(value["report"]) if value.get("report") is not None else None,
                int(value.get("created_at") or now),
                int(value.get("updated_at") or now),
            )
        elif t == "usage_events":
            known = {"event_id", "event_type", "user_id", "created_at", "result"}
            extra = {k: v for k, v in value.items() if k not in known}
            sql = (
                "INSERT INTO `usage_events` "
                "(`event_id`, `event_type`, `user_id`, `created_at`, `result`, `extra_json`) "
                "VALUES (%s, %s, %s, %s, %s, %s) "
                "ON DUPLICATE KEY UPDATE "
                "`event_type`=VALUES(`event_type`), `user_id`=VALUES(`user_id`), "
                "`created_at`=VALUES(`created_at`), `result`=VALUES(`result`), "
                "`extra_json`=VALUES(`extra_json`)"
            )
            params = (
                str(value.get("event_id") or key),
                str(value["event_type"]),
                str(value.get("user_id") or value.get("actor_user_id") or ""),
                int(value.get("created_at") or now),
                str(value.get("result") or "ok")[:64],
                _dumps_json(extra) if extra else None,
            )
        else:
            raise StorageError(f"不支持的表名：{t}")

        with self._db.cursor(commit=True) as cur:
            cur.execute(sql, params)


__all__ = ["MySQLTableStore", "StorageCorruptedError", "StorageError"]
