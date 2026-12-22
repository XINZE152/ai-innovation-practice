"""MySQL 8.0 幂等建库建表与可选 JSON 历史数据导入脚本（MYSQL-MIGRATION-01）。

用法：
    # 1) 按 .env / 环境变量建库并创建全部 6 张业务表（幂等，可重复执行）
    python backend/scripts/database_setup.py

    # 2) 仅检查库与 6 张表是否齐全（只读）
    python backend/scripts/database_setup.py --check

    # 3) 可选：将历史 JSON 目录（如 backend/.data）中的数据幂等导入 MySQL
    python backend/scripts/database_setup.py --import-json backend/.data
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import sys
from typing import Any, Dict

ROOT = Path(__file__).resolve().parents[2]
BACKEND = ROOT / "backend"
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from app.config import read_dotenv  # noqa: E402
from app.services.db import (  # noqa: E402
    REQUIRED_TABLES,
    StorageError,
    connect_mysql,
    ensure_database_and_tables,
    validate_database_name,
)
from app.services.storage import MySQLTableStore  # noqa: E402
from app.config import Settings  # noqa: E402
from app.services.db import MySQLDatabase  # noqa: E402


def _resolve_mysql_params() -> Dict[str, Any]:
    merged = read_dotenv()
    for key in ("MYSQL_HOST", "MYSQL_PORT", "MYSQL_USER", "MYSQL_PASSWORD", "MYSQL_DATABASE"):
        if key in os.environ and os.environ[key].strip():
            merged[key] = os.environ[key].strip()
    host = (merged.get("MYSQL_HOST") or "127.0.0.1").strip()
    port = int((merged.get("MYSQL_PORT") or "3306").strip())
    user = (merged.get("MYSQL_USER") or "").strip()
    password = (merged.get("MYSQL_PASSWORD") or "").strip()
    database = (merged.get("MYSQL_DATABASE") or "ai_career").strip()
    for label, val in (("MYSQL_USER", user), ("MYSQL_PASSWORD", password), ("MYSQL_DATABASE", database)):
        if not val or val.startswith("YOUR_"):
            raise StorageError(f"缺少有效的 {label} 配置，请先在 .env 或环境变量中填写")
    return {
        "host": host,
        "port": port,
        "user": user,
        "password": password,
        "database": validate_database_name(database),
    }


def _check_only(params: Dict[str, Any]) -> int:
    conn = connect_mysql(
        params["host"],
        params["port"],
        params["user"],
        params["password"],
        database=params["database"],
    )
    try:
        with conn.cursor() as cur:
            cur.execute("SHOW TABLES")
            existing = {str(next(iter(r.values()))).lower() for r in cur.fetchall()}
    finally:
        conn.close()
    missing = [t for t in REQUIRED_TABLES if t not in existing]
    if missing:
        print(f"缺失数据表：{', '.join(missing)}", file=sys.stderr)
        return 1
    print(
        f"MySQL 检查通过：{params['host']}:{params['port']}/{params['database']} "
        f"({len(REQUIRED_TABLES)} 张表齐全：{', '.join(REQUIRED_TABLES)})"
    )
    return 0


def _import_json_dir(params: Dict[str, Any], json_dir: Path) -> None:
    if not json_dir.is_dir():
        raise StorageError(f"JSON 目录不存在：{json_dir}")
    settings = Settings(
        session_secret="setup-placeholder",
        llm_api_key="setup-placeholder",
        mysql_host=params["host"],
        mysql_port=params["port"],
        mysql_user=params["user"],
        mysql_password=params["password"],
        mysql_database=params["database"],
    )
    db = MySQLDatabase(settings, verify_schema=True)
    file_map = (
        ("users.json", "users", "users"),
        ("jobs.json", "jobs", "jobs"),
        ("profile.json", "profiles", "profiles"),
        ("resumes.json", "resumes", "resumes"),
        ("interviews.json", "interviews", "interviews"),
        ("usage_events.json", "usage_events", "usage_events"),
    )
    for filename, json_collection, table in file_map:
        path = json_dir / filename
        if not path.is_file():
            print(f"  [跳过] {filename} 不存在")
            continue
        raw = json.loads(path.read_text(encoding="utf-8"))
        bucket = raw.get(json_collection) if isinstance(raw, dict) else None
        if not isinstance(bucket, dict):
            print(f"  [跳过] {filename} 结构不含集合 {json_collection}")
            continue
        store = MySQLTableStore(db, table)
        count = 0
        for key, item in bucket.items():
            if isinstance(item, dict):
                store.put(str(key), item)
                count += 1
        print(f"  [导入] {filename} -> `{table}`：{count} 条")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="MySQL 8.0 幂等建库建表与可选 JSON 导入")
    parser.add_argument("--check", action="store_true", help="仅检查库与 6 张表是否齐全")
    parser.add_argument(
        "--import-json",
        dest="import_json",
        default="",
        help="可选：将指定目录下的旧 JSON 数据文件导入 MySQL",
    )
    args = parser.parse_args(argv)

    try:
        params = _resolve_mysql_params()
        if args.check:
            return _check_only(params)
        tables = ensure_database_and_tables(
            params["host"],
            params["port"],
            params["user"],
            params["password"],
            params["database"],
        )
        print(
            f"MySQL 建库建表完成：{params['host']}:{params['port']}/{params['database']} "
            f"({len(tables)} 张表：{', '.join(tables)})"
        )
        if args.import_json:
            target = Path(args.import_json)
            if not target.is_absolute():
                target = ROOT / target
            print(f"开始从 {target} 导入历史 JSON 数据：")
            _import_json_dir(params, target)
        return 0
    except Exception as exc:  # noqa: BLE001
        print(f"database_setup 失败：{exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
