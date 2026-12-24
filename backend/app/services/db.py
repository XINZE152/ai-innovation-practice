"""MySQL 8.0 连接管理与 DDL 定义（MYSQL-MIGRATION-01）。

轻量原生方案：PyMySQL + 参数化 SQL，不引入 ORM / Alembic。
- 所有建表语句集中定义于 `TABLE_DDLS`，供 `backend/scripts/database_setup.py` 执行；
- `MySQLDatabase` 提供线程安全连接获取、事务上下文与启动期 fail-closed 表检查。
"""
from __future__ import annotations

from contextlib import contextmanager
import logging
import re
import threading
import time
from typing import Any, Dict, Iterator, Sequence, Tuple

import pymysql
from pymysql.cursors import DictCursor

from app.config import Settings

logger = logging.getLogger("app.db")

REQUIRED_TABLES: Tuple[str, ...] = (
    "users",
    "jobs",
    "profiles",
    "resumes",
    "interviews",
    "usage_events",
)

_DB_NAME_RE = re.compile(r"^[A-Za-z0-9_]{1,64}$")

TABLE_DDLS: Dict[str, str] = {
    "users": """
        CREATE TABLE IF NOT EXISTS `users` (
            `user_id` VARCHAR(32) NOT NULL,
            `account` VARCHAR(64) NOT NULL,
            `password_hash` VARCHAR(255) NOT NULL,
            `display_name` VARCHAR(64) NOT NULL,
            `role` VARCHAR(16) NOT NULL,
            `email` VARCHAR(128) NULL,
            `grade` VARCHAR(32) NULL,
            `created_at` BIGINT NOT NULL,
            `extra_json` JSON NULL,
            PRIMARY KEY (`user_id`),
            UNIQUE KEY `uk_users_account` (`account`),
            KEY `idx_users_role` (`role`)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
    """,
    "jobs": """
        CREATE TABLE IF NOT EXISTS `jobs` (
            `job_id` VARCHAR(32) NOT NULL,
            `creator_user_id` VARCHAR(32) NOT NULL,
            `creator_role` VARCHAR(16) NOT NULL,
            `company_name` VARCHAR(128) NOT NULL,
            `position_name` VARCHAR(128) NOT NULL,
            `jd_text` MEDIUMTEXT NOT NULL,
            `internship_period` VARCHAR(128) NULL,
            `created_at` BIGINT NOT NULL,
            `extra_json` JSON NULL,
            PRIMARY KEY (`job_id`),
            KEY `idx_jobs_creator` (`creator_user_id`),
            KEY `idx_jobs_created` (`created_at`)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
    """,
    "profiles": """
        CREATE TABLE IF NOT EXISTS `profiles` (
            `user_id` VARCHAR(32) NOT NULL,
            `export_authorized` TINYINT(1) NOT NULL DEFAULT 0,
            `available_period` VARCHAR(128) NULL,
            `skills_json` JSON NOT NULL,
            `updated_at` BIGINT NOT NULL,
            PRIMARY KEY (`user_id`),
            KEY `idx_profiles_export` (`export_authorized`)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
    """,
    "resumes": """
        CREATE TABLE IF NOT EXISTS `resumes` (
            `resume_id` VARCHAR(32) NOT NULL,
            `user_id` VARCHAR(32) NOT NULL,
            `title` VARCHAR(128) NOT NULL,
            `name` VARCHAR(64) NOT NULL DEFAULT '',
            `phone` VARCHAR(64) NOT NULL DEFAULT '',
            `email` VARCHAR(128) NOT NULL DEFAULT '',
            `github` VARCHAR(255) NOT NULL DEFAULT '',
            `summary` TEXT NOT NULL,
            `education` VARCHAR(255) NOT NULL DEFAULT '',
            `self_review` TEXT NOT NULL,
            `theme` VARCHAR(32) NOT NULL DEFAULT 'blue',
            `photo_data` MEDIUMTEXT NOT NULL,
            `skills_json` JSON NOT NULL,
            `projects_json` JSON NOT NULL,
            `education_items_json` JSON NOT NULL,
            `internships_json` JSON NOT NULL,
            `created_at` BIGINT NOT NULL,
            `updated_at` BIGINT NOT NULL,
            PRIMARY KEY (`resume_id`),
            KEY `idx_resumes_user` (`user_id`),
            KEY `idx_resumes_updated` (`updated_at`)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
    """,
    "interviews": """
        CREATE TABLE IF NOT EXISTS `interviews` (
            `interview_id` VARCHAR(32) NOT NULL,
            `user_id` VARCHAR(32) NOT NULL,
            `resume_id` VARCHAR(32) NULL,
            `mode` VARCHAR(16) NOT NULL DEFAULT 'voice',
            `state` VARCHAR(32) NOT NULL,
            `round` INT NOT NULL DEFAULT 0,
            `questions_json` JSON NOT NULL,
            `answers_json` JSON NOT NULL,
            `audit_metadata_json` JSON NOT NULL,
            `report_json` JSON NULL,
            `created_at` BIGINT NOT NULL,
            `updated_at` BIGINT NOT NULL,
            PRIMARY KEY (`interview_id`),
            KEY `idx_interviews_user` (`user_id`),
            KEY `idx_interviews_state` (`state`)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
    """,
    "usage_events": """
        CREATE TABLE IF NOT EXISTS `usage_events` (
            `event_id` VARCHAR(32) NOT NULL,
            `event_type` VARCHAR(32) NOT NULL,
            `user_id` VARCHAR(32) NOT NULL,
            `created_at` BIGINT NOT NULL,
            `result` VARCHAR(64) NOT NULL DEFAULT 'ok',
            `extra_json` JSON NULL,
            PRIMARY KEY (`event_id`),
            KEY `idx_usage_user_type` (`user_id`, `event_type`),
            KEY `idx_usage_created` (`created_at`)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
    """,
}


class StorageError(RuntimeError):
    """数据库连接失败、表结构缺失或数据不合法（fail-closed）。"""


# 向后兼容别名（既有异常处理器与测试引用）
StorageCorruptedError = StorageError


def validate_database_name(name: str) -> str:
    clean = str(name or "").strip()
    if not _DB_NAME_RE.match(clean):
        raise StorageError(f"数据库名不合法：{name!r}（仅允许字母、数字、下划线，长度 1-64）")
    return clean


def connect_mysql(
    host: str,
    port: int,
    user: str,
    password: str,
    database: str | None = None,
    *,
    connect_timeout: int = 8,
) -> pymysql.connections.Connection:
    kwargs: Dict[str, Any] = {
        "host": host,
        "port": int(port),
        "user": user,
        "password": password,
        "charset": "utf8mb4",
        "cursorclass": DictCursor,
        "autocommit": False,
        "connect_timeout": connect_timeout,
        "read_timeout": 20,
        "write_timeout": 20,
    }
    if database:
        kwargs["database"] = validate_database_name(database)
    try:
        return pymysql.connect(**kwargs)
    except Exception as exc:  # noqa: BLE001
        logger.error(
            "db.connect_failed host=%s port=%s db=%s error_type=%s",
            host,
            port,
            database or "",
            type(exc).__name__,
        )
        raise StorageError(
            f"连接 MySQL 失败（{host}:{port}/{database or ''}）：{exc}"
        ) from exc


def ensure_database_and_tables(
    host: str,
    port: int,
    user: str,
    password: str,
    database: str,
) -> Tuple[str, ...]:
    """幂等创建数据库与全部 6 张业务表，返回表名元组。"""
    db_name = validate_database_name(database)
    conn = connect_mysql(host, port, user, password, database=None)
    try:
        with conn.cursor() as cur:
            cur.execute(
                f"CREATE DATABASE IF NOT EXISTS `{db_name}` "
                "DEFAULT CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci"
            )
            cur.execute(f"USE `{db_name}`")
            for table in REQUIRED_TABLES:
                cur.execute(TABLE_DDLS[table])
        conn.commit()
    finally:
        conn.close()
    return REQUIRED_TABLES


def _sql_preview(query: Any, max_len: int = 200) -> str:
    """压缩 SQL 空白并截断，绝不包含绑定参数值，防敏感信息泄露。"""
    text = " ".join(str(query or "").split())
    return text[:max_len] + ("..." if len(text) > max_len else "")


class _LoggingCursor:
    """轻量游标代理：记录慢查询（>= slow_query_ms）与 SQL 异常（不打印参数值）。"""

    def __init__(self, inner: DictCursor, slow_query_ms: int) -> None:
        self._inner = inner
        self._slow_query_ms = max(0, int(slow_query_ms))

    def execute(self, query: Any, args: Any = None) -> int:
        start = time.perf_counter()
        try:
            result = self._inner.execute(query, args)
        except Exception as exc:
            elapsed_ms = round((time.perf_counter() - start) * 1000, 2)
            logger.error(
                "db.query_error",
                extra={
                    "fields": {
                        "duration_ms": elapsed_ms,
                        "sql": _sql_preview(query),
                        "error_type": type(exc).__name__,
                    }
                },
                exc_info=True,
            )
            raise
        elapsed_ms = round((time.perf_counter() - start) * 1000, 2)
        if elapsed_ms >= self._slow_query_ms:
            logger.warning(
                "db.slow_query",
                extra={
                    "fields": {
                        "duration_ms": elapsed_ms,
                        "threshold_ms": self._slow_query_ms,
                        "rowcount": getattr(self._inner, "rowcount", -1),
                        "sql": _sql_preview(query),
                    }
                },
            )
        return result

    def executemany(self, query: Any, args: Any) -> int:
        start = time.perf_counter()
        try:
            result = self._inner.executemany(query, args)
        except Exception as exc:
            elapsed_ms = round((time.perf_counter() - start) * 1000, 2)
            logger.error(
                "db.executemany_error",
                extra={
                    "fields": {
                        "duration_ms": elapsed_ms,
                        "sql": _sql_preview(query),
                        "error_type": type(exc).__name__,
                    }
                },
                exc_info=True,
            )
            raise
        elapsed_ms = round((time.perf_counter() - start) * 1000, 2)
        if elapsed_ms >= self._slow_query_ms:
            logger.warning(
                "db.slow_executemany",
                extra={
                    "fields": {
                        "duration_ms": elapsed_ms,
                        "threshold_ms": self._slow_query_ms,
                        "rowcount": getattr(self._inner, "rowcount", -1),
                        "sql": _sql_preview(query),
                    }
                },
            )
        return result

    def __getattr__(self, name: str) -> Any:
        return getattr(self._inner, name)

    def __iter__(self) -> Iterator[Any]:
        return iter(self._inner)


class MySQLDatabase:
    """线程安全的 MySQL 连接封装（供全进程各业务服务共享）。"""

    def __init__(self, settings: Settings, *, verify_schema: bool = True) -> None:
        self._host = settings.mysql_host
        self._port = settings.mysql_port
        self._user = settings.mysql_user
        self._password = settings.mysql_password
        self._database = validate_database_name(settings.mysql_database)
        self._slow_query_ms = settings.log_slow_query_ms
        self.lock = threading.RLock()
        if verify_schema:
            self.verify_tables()

    @property
    def database(self) -> str:
        return self._database

    def _connect(self) -> pymysql.connections.Connection:
        return connect_mysql(
            self._host,
            self._port,
            self._user,
            self._password,
            database=self._database,
        )

    @contextmanager
    def cursor(self, *, commit: bool = False) -> Iterator[DictCursor]:
        conn = self._connect()
        try:
            with conn.cursor() as cur:
                yield _LoggingCursor(cur, self._slow_query_ms)
            if commit:
                conn.commit()
        except Exception as exc:
            try:
                conn.rollback()
            except Exception:  # noqa: BLE001
                pass
            if isinstance(exc, StorageError):
                raise
            raise StorageError(f"MySQL 执行失败：{exc}") from exc
        finally:
            conn.close()

    def verify_tables(self, required: Sequence[str] = REQUIRED_TABLES) -> None:
        """启动期 fail-closed 检查：库连通且 6 张表齐全，缺表提示先运行 database_setup.py。"""
        with self.cursor() as cur:
            cur.execute("SHOW TABLES")
            existing = {
                str(next(iter(row.values()))).lower()
                for row in cur.fetchall()
            }
        missing = [t for t in required if t.lower() not in existing]
        if missing:
            raise StorageError(
                "MySQL 缺少数据表 "
                + ", ".join(missing)
                + "；请先执行：python backend/scripts/database_setup.py"
            )
