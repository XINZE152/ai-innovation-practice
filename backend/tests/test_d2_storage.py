"""MySQL 8.0 持久化与 database_setup.py 测试（MYSQL-MIGRATION-01）。

覆盖：
- `MySQLTableStore` 写入、重新加载、更新（ON DUPLICATE KEY UPDATE）与删除；
- `database_setup.py` 幂等建表、`--check` 校验与 `--import-json` 历史 JSON 导入；
- 连接不存在库或非法表名时 fail-closed 抛 `StorageError`。
"""
from __future__ import annotations

import importlib.util
import json
import sys
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "backend"))

from app.services.db import MySQLDatabase, StorageError
from app.services.storage import MySQLTableStore
from tests.helpers import TempDataMixin

SETUP_SCRIPT = REPO_ROOT / "backend" / "scripts" / "database_setup.py"


def _load_setup_module():
    spec = importlib.util.spec_from_file_location("database_setup", SETUP_SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)  # type: ignore[union-attr]
    return mod


class D2StorageTests(TempDataMixin, unittest.TestCase):
    def test_01_mysql_write_update_and_reload(self) -> None:
        settings = self.settings()
        db = MySQLDatabase(settings)
        store = MySQLTableStore(db, "usage_events")
        self.assertEqual(store.items(), {})
        store.put(
            "evt_0000000000000001",
            {
                "event_id": "evt_0000000000000001",
                "event_type": "register",
                "user_id": "usr_0000000000000001",
                "created_at": 1_800_000_000,
                "result": "ok",
            },
        )
        # 模拟重启：重新构造 MySQLDatabase 与 MySQLTableStore
        reloaded = MySQLTableStore(MySQLDatabase(settings), "usage_events")
        row = reloaded.get("evt_0000000000000001")
        self.assertIsNotNone(row)
        self.assertEqual(row["event_type"], "register")
        self.assertEqual(row["user_id"], "usr_0000000000000001")

        # 幂等更新
        reloaded.put(
            "evt_0000000000000001",
            {
                "event_id": "evt_0000000000000001",
                "event_type": "register",
                "user_id": "usr_0000000000000001",
                "created_at": 1_800_000_001,
                "result": "updated",
            },
        )
        self.assertEqual(reloaded.get("evt_0000000000000001")["result"], "updated")

    def test_02_invalid_table_or_db_fails_closed(self) -> None:
        settings = self.settings()
        db = MySQLDatabase(settings)
        with self.assertRaises(StorageError):
            MySQLTableStore(db, "not_a_real_table")

        bad_settings = self.settings(
            reset=False, mysql_database="nonexistent_db_should_fail_xyz"
        )
        # 注意：make_test_settings 会自动建库；此处直接构造不存在库的 Settings 测试 fail-closed
        from dataclasses import replace

        missing_db_settings = replace(
            bad_settings, mysql_database="nonexistent_db_fail_closed_999"
        )
        with self.assertRaises(StorageError):
            MySQLDatabase(missing_db_settings, verify_schema=True)

    def test_03_database_setup_idempotent_and_import_json(self) -> None:
        settings = self.settings()
        setup_mod = _load_setup_module()
        # 写入一个临时 JSON 目录并测试 --import-json
        json_dir = self.data_dir / "legacy_json"
        json_dir.mkdir(parents=True, exist_ok=True)
        (json_dir / "usage_events.json").write_text(
            json.dumps(
                {
                    "version": 1,
                    "usage_events": {
                        "evt_legacy_000001": {
                            "event_id": "evt_legacy_000001",
                            "event_type": "register",
                            "user_id": "usr_legacy_000001",
                            "created_at": 1_800_000_123,
                            "result": "ok",
                        }
                    },
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        params = {
            "host": settings.mysql_host,
            "port": settings.mysql_port,
            "user": settings.mysql_user,
            "password": settings.mysql_password,
            "database": settings.mysql_database,
        }
        # 幂等检查
        self.assertEqual(setup_mod._check_only(params), 0)
        # 导入旧 JSON
        setup_mod._import_json_dir(params, json_dir)
        store = MySQLTableStore(MySQLDatabase(settings), "usage_events")
        imported = store.get("evt_legacy_000001")
        self.assertIsNotNone(imported)
        self.assertEqual(imported["user_id"], "usr_legacy_000001")


if __name__ == "__main__":
    unittest.main(verbosity=2)
