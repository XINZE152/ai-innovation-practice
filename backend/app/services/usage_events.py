"""usage_event 存储与埋点（D6-01）。

用途：Q5 证据三件套中「usage_event 导出」的数据源。D4 只有二/7 批量下载
（`resume_batch_download`）会写事件；D6 把 Q5 定义的三个业务节点接入埋点：

- `AuthService.register` 成功创建账号后 → `register`（按 user_id + event_type 幂等）
- `ResumeService.create` 成功创建简历后 → `resume_created`（每份简历一条）
- `InterviewService` 状态机进入 `completed` 后 → `interview_completed`（每场一条）

设计约束（对齐 `docs/api/usage.md` §0.1 与 `PROJECT_RULES.md` 3.2）：
- 事件**只含 5 个白名单字段**：event_id / event_type / user_id / created_at / result；
  绝不写入音频、转写文本、简历正文、JD 原文、学生名单、密钥。
- **单实例**：全进程只构造一个 `UsageEventStore`（在 `build_runtime()` 中创建后注入
  AuthService / ResumeService / InterviewService / RecommendationService /
  UsageExportService）。多个 `JsonKVStore` 实例指向同一文件会各自持有内存缓存，
  后写者覆盖先写者，导致事件丢失。
- **失败不阻断**：埋点写入异常只记录 `usage_event_write_failed` 日志（不含敏感内容），
  注册 / 简历 / 面试的业务响应保持不变，避免日志系统故障影响主流程。
- 存储仍为 JSON 文件（`backend/.data/usage_events.json`，`JsonKVStore` 原子替换），
  不引入数据库（决策记录 §6.5）。
"""
from __future__ import annotations

import logging
import secrets
import time
from typing import Any, Dict, List, Optional

from app.services.storage import JsonKVStore

logger = logging.getLogger("app.usage_events")

# Q5 有效用户定义的三事件：注册 → 生成 1 份简历 → 完成 1 次语音面试
Q5_EVENT_TYPES = ("register", "resume_created", "interview_completed")
# 导出与落盘共用的 5 列白名单（顺序固定，见 docs/api/usage.md §0.1）
EVENT_FIELDS = ("event_id", "event_type", "user_id", "created_at", "result")
# result 为自定义摘要时的长度上限（避免把业务正文塞进 result）
RESULT_MAX = 64


class UsageEventStore:
    """usage_event 存储：JsonKVStore 原子替换，重启可读回（不建数据库）。"""

    COLLECTION = "usage_events"

    def __init__(self, file_value: str) -> None:
        self._kv = JsonKVStore(file_value, self.COLLECTION)
        self.lock = self._kv.lock

    def put(self, event: Dict[str, Any]) -> None:
        with self.lock:
            self._kv.put(event["event_id"], event)

    def events(self) -> List[Dict[str, Any]]:
        with self.lock:
            rows = list(self._kv.items().values())
        return sorted(rows, key=lambda item: int(item.get("created_at", 0) or 0))

    def count(self) -> int:
        with self.lock:
            return len(self._kv.items())

    def find(self, event_type: str, user_id: str) -> Optional[Dict[str, Any]]:
        """按 (event_type, user_id) 查重，用于 register 幂等。"""
        with self.lock:
            for item in self._kv.items().values():
                if str(item.get("event_type", "")) != event_type:
                    continue
                owner = item.get("user_id") or item.get("actor_user_id") or ""
                if str(owner) == user_id:
                    return dict(item)
        return None


def record_event(
    store: Any,
    event_type: str,
    user_id: str,
    result: str = "ok",
    *,
    dedupe: bool = False,
) -> Optional[str]:
    """写入一条 usage_event；返回 event_id，跳过或失败时返回 None。

    - `dedupe=True`：同一 (event_type, user_id) 已存在则跳过（register 幂等）。
    - 任何异常都被吞掉并记录 `usage_event_write_failed`，**不阻断主流程**。
    """
    if store is None:  # 未注入（例如纯业务层单测）时不静默造事件
        return None
    try:
        if not event_type or not user_id:
            logger.error("usage_event_write_failed reason=invalid_event")
            return None
        if dedupe and store.find(event_type, str(user_id)) is not None:
            return None
        event = {
            "event_id": "evt_" + secrets.token_hex(8),
            "event_type": str(event_type),
            "user_id": str(user_id),
            "created_at": int(time.time()),
            "result": (str(result) if result else "ok")[:RESULT_MAX],
        }
        store.put(event)
        return event["event_id"]
    except Exception:  # noqa: BLE001 - 埋点失败绝不向上抛
        # 只记事件类型，不记账号、简历正文、音频、转写或密钥
        logger.error("usage_event_write_failed event_type=%s", str(event_type)[:32])
        return None
