"""D2 JSON 持久化测试（标准库 unittest）。

覆盖：原子替换写入与重新加载、文件不存在重建空库、
文件损坏 / 结构不合法时 fail-closed 拒绝启动、临时文件不残留。
"""
from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.services.storage import JsonKVStore, StorageCorruptedError
from tests.helpers import TempDataMixin


class D2StorageTests(TempDataMixin, unittest.TestCase):
    def test_01_atomic_write_and_reload(self) -> None:
        path = self.data_dir / "store.json"
        store = JsonKVStore(str(path), "items")
        self.assertFalse(store.exists)
        store.put("a", {"name": "第一条", "value": 1})
        self.assertTrue(store.exists)
        self.assertFalse(path.with_name("store.json.tmp").exists())

        reloaded = JsonKVStore(str(path), "items")
        self.assertEqual(reloaded.get("a"), {"name": "第一条", "value": 1})
        self.assertEqual(set(reloaded.items()), {"a"})

    def test_02_missing_file_rebuilds_empty_store(self) -> None:
        store = JsonKVStore(str(self.data_dir / "missing.json"), "items")
        self.assertFalse(store.exists)
        self.assertEqual(store.items(), {})
        self.assertIsNone(store.get("anything"))

    def test_03_corrupted_file_fails_closed(self) -> None:
        path = self.data_dir / "broken.json"
        path.write_text("{not-json", encoding="utf-8")
        with self.assertRaises(StorageCorruptedError):
            JsonKVStore(str(path), "items")
        # 损坏文件不得被空库覆盖
        self.assertEqual(path.read_text(encoding="utf-8"), "{not-json")

    def test_04_wrong_structure_fails_closed(self) -> None:
        path = self.data_dir / "wrong.json"
        path.write_text(
            json.dumps({"version": 2, "items": {}}), encoding="utf-8"
        )
        with self.assertRaises(StorageCorruptedError):
            JsonKVStore(str(path), "items")

        path.write_text(
            json.dumps({"version": 1, "items": {"a": "not-an-object"}}),
            encoding="utf-8",
        )
        with self.assertRaises(StorageCorruptedError):
            JsonKVStore(str(path), "items")


if __name__ == "__main__":
    unittest.main(verbosity=2)
