"""JSON 文件持久化（D2-01）。

不引入数据库 / ORM / 迁移框架，仅用标准库实现：
- 写入采用「临时文件 + fsync + os.replace」原子替换，避免半写损坏；
- 读取策略（见 docs/决策记录.md §6.5）：**文件不存在 → 重建空库**；
  **文件存在但 JSON 损坏或结构不合法 → 抛 StorageCorruptedError，启动失败（fail-closed）**；
- 所有数据文件位于 backend/.data/，已被 .gitignore 忽略。
"""
from __future__ import annotations

import json
import os
import threading
from pathlib import Path
from typing import Any, Dict, Optional

from app.config import resolve_data_path


class StorageCorruptedError(RuntimeError):
    """数据文件存在但损坏：拒绝启动，避免以空库覆盖真实取证数据。"""


class JsonKVStore:
    """单集合 JSON 键值存储。key 为字符串，value 为 dict。"""

    VERSION = 1

    def __init__(self, file_value: str, collection: str) -> None:
        self._path = resolve_data_path(file_value)
        self._collection = collection
        self.lock = threading.RLock()
        self._items: Dict[str, Dict[str, Any]] = {}
        self._load()

    @property
    def path(self) -> Path:
        return self._path

    @property
    def exists(self) -> bool:
        return self._path.is_file()

    def _load(self) -> None:
        if not self._path.is_file():
            # 文件不存在：重建空库（首次启动 / 全新取证环境）
            self._items = {}
            return
        try:
            raw = json.loads(self._path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise StorageCorruptedError(
                f"数据文件损坏，拒绝启动：{self._path.name}"
            ) from exc
        if (
            not isinstance(raw, dict)
            or raw.get("version") != self.VERSION
            or not isinstance(raw.get(self._collection), dict)
        ):
            raise StorageCorruptedError(
                f"数据文件结构不合法，拒绝启动：{self._path.name}"
            )
        try:
            self._items = {
                str(key): dict(value)
                for key, value in raw[self._collection].items()
            }
        except (TypeError, ValueError, AttributeError) as exc:
            raise StorageCorruptedError(
                f"数据文件内容不合法，拒绝启动：{self._path.name}"
            ) from exc

    def _persist(self) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self._path.with_name(self._path.name + ".tmp")
        payload = {"version": self.VERSION, self._collection: self._items}
        with tmp.open("w", encoding="utf-8") as handle:
            json.dump(payload, handle, ensure_ascii=False, sort_keys=True)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, self._path)  # 原子替换

    def get(self, key: str) -> Optional[Dict[str, Any]]:
        with self.lock:
            value = self._items.get(key)
            return dict(value) if value is not None else None

    def items(self) -> Dict[str, Dict[str, Any]]:
        with self.lock:
            return {key: dict(value) for key, value in self._items.items()}

    def put(self, key: str, value: Dict[str, Any]) -> None:
        with self.lock:
            self._items[key] = dict(value)
            self._persist()
