"""MySQL 自动化测试辅助模块（MYSQL-MIGRATION-01）。

所有测试统一连接隔离的测试库（默认 `ai_career_test`，绝不碰正式库 `ai_career`），
每个测试用例 `setUp()` 调用 `make_test_settings()` 自动确保 6 张表存在并 `TRUNCATE` 清空，
保证 125+ 项测试完全隔离、可重复运行。
"""
from __future__ import annotations

import os
import secrets
from pathlib import Path
import sys
from typing import Any

BACKEND = Path(__file__).resolve().parents[1]
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from app.config import Settings, read_dotenv  # noqa: E402
from app.services.db import (  # noqa: E402
    REQUIRED_TABLES,
    MySQLDatabase,
    ensure_database_and_tables,
)

_SCHEMA_READY = False


def get_test_mysql_params() -> dict[str, Any]:
    merged = read_dotenv()
    for key in ("MYSQL_HOST", "MYSQL_PORT", "MYSQL_USER", "MYSQL_PASSWORD", "MYSQL_TEST_DATABASE"):
        if key in os.environ and os.environ[key].strip():
            merged[key] = os.environ[key].strip()
    host = (merged.get("MYSQL_HOST") or "127.0.0.1").strip()
    port = int((merged.get("MYSQL_PORT") or "3306").strip())
    user = (merged.get("MYSQL_USER") or "root").strip()
    password = (merged.get("MYSQL_PASSWORD") or "").strip()
    database = (merged.get("MYSQL_TEST_DATABASE") or "ai_career_test").strip()
    if database.lower() == "ai_career":
        database = "ai_career_test"
    return {
        "host": host,
        "port": port,
        "user": user,
        "password": password,
        "database": database,
    }


def make_test_settings(*, reset: bool = True, **overrides: Any) -> Settings:
    """构造指向隔离 MySQL 测试库的 Settings；默认在每次调用时清空 6 张表。"""
    global _SCHEMA_READY
    params = get_test_mysql_params()
    db_name = str(overrides.pop("mysql_database", params["database"]))
    host = str(overrides.pop("mysql_host", params["host"]))
    port = int(overrides.pop("mysql_port", params["port"]))
    user = str(overrides.pop("mysql_user", params["user"]))
    password = str(overrides.pop("mysql_password", params["password"]))

    if not _SCHEMA_READY or db_name != params["database"]:
        ensure_database_and_tables(host, port, user, password, db_name)
        if db_name == params["database"]:
            _SCHEMA_READY = True

    settings = Settings(
        session_secret=overrides.pop("session_secret", secrets.token_hex(32)),
        llm_api_key=overrides.pop("llm_api_key", secrets.token_hex(16)),
        mysql_host=host,
        mysql_port=port,
        mysql_user=user,
        mysql_password=password,
        mysql_database=db_name,
        pbkdf2_iterations=overrides.pop("pbkdf2_iterations", 1_000),
        **overrides,
    )
    if reset:
        reset_tables(settings)
    return settings


def reset_tables(settings: Settings) -> None:
    db = MySQLDatabase(settings, verify_schema=True)
    with db.cursor(commit=True) as cur:
        for table in REQUIRED_TABLES:
            cur.execute(f"TRUNCATE TABLE `{table}`")
