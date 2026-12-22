#!/usr/bin/env python
"""Q5 三事件证据核对（MYSQL-MIGRATION-01）—— 只读脚本，不修改任何数据。

用途：核对 MySQL `usage_events` 表里每位（拟）有效用户是否完成 Q5 定义的三个事件：
`register` → `resume_created` → `interview_completed`。

退出码：
- 0：所有被核对用户三事件齐全；
- 1：存在缺项（含「指定用户完全没有事件」与「表为空」）；
- 2：数据库不可达、配置缺失或表缺失（fail-closed）。

示例：
  python backend/scripts/verify_q5_evidence.py
  python backend/scripts/verify_q5_evidence.py --database ai_career
  python backend/scripts/verify_q5_evidence.py --user-id usr_ab12... --json
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT / "backend") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "backend"))

from app.config import Settings, read_dotenv  # noqa: E402
from app.services.db import MySQLDatabase, StorageError  # noqa: E402
from app.services.usage_events import Q5_EVENT_TYPES, UsageEventStore  # noqa: E402

EXIT_OK = 0
EXIT_MISSING = 1
EXIT_UNREADABLE = 2


def _iso(timestamp: Any) -> str:
    try:
        return datetime.fromtimestamp(
            int(timestamp), tz=timezone.utc
        ).strftime("%Y-%m-%dT%H:%M:%SZ")
    except (TypeError, ValueError, OSError, OverflowError):
        return str(timestamp)


def _resolve_settings(database_override: Optional[str] = None) -> Settings:
    merged = read_dotenv()
    for key in ("MYSQL_HOST", "MYSQL_PORT", "MYSQL_USER", "MYSQL_PASSWORD", "MYSQL_DATABASE"):
        if key in os.environ and os.environ[key].strip():
            merged[key] = os.environ[key].strip()
    user = (merged.get("MYSQL_USER") or "").strip()
    password = (merged.get("MYSQL_PASSWORD") or "").strip()
    database = (database_override or merged.get("MYSQL_DATABASE") or "ai_career").strip()
    for label, val in (("MYSQL_USER", user), ("MYSQL_PASSWORD", password), ("MYSQL_DATABASE", database)):
        if not val or val.startswith("YOUR_"):
            raise StorageError(f"缺少有效配置 {label}")
    return Settings(
        session_secret="verify-only",
        llm_api_key="verify-only",
        mysql_host=(merged.get("MYSQL_HOST") or "127.0.0.1").strip(),
        mysql_port=int((merged.get("MYSQL_PORT") or "3306").strip()),
        mysql_user=user,
        mysql_password=password,
        mysql_database=database,
    )


def load_events(database_override: Optional[str] = None) -> List[Dict[str, Any]]:
    """从 MySQL `usage_events` 表只读读取事件列表。"""
    settings = _resolve_settings(database_override)
    db = MySQLDatabase(settings, verify_schema=True)
    return UsageEventStore(db).events()


def summarize(
    events: Sequence[Dict[str, Any]],
    user_ids: Optional[Sequence[str]] = None,
) -> Dict[str, Any]:
    """按 user_id 汇总三事件齐全情况。纯内存计算，无副作用。"""
    by_user: Dict[str, Dict[str, Any]] = {}
    for item in events:
        owner = str(item.get("user_id") or item.get("actor_user_id") or "")
        if not owner:
            continue
        bucket = by_user.setdefault(owner, {})
        event_type = str(item.get("event_type") or "")
        entry = bucket.setdefault(
            event_type, {"first_at": item.get("created_at"), "count": 0}
        )
        entry["count"] += 1

    candidates = list(user_ids) if user_ids else sorted(by_user)
    rows: List[Dict[str, Any]] = []
    for user_id in candidates:
        bucket = by_user.get(user_id, {})
        missing = [t for t in Q5_EVENT_TYPES if t not in bucket]
        rows.append(
            {
                "user_id": user_id,
                "complete": not missing,
                "missing": missing,
                "events": {
                    event_type: {
                        "count": bucket[event_type]["count"],
                        "first_at": _iso(bucket[event_type]["first_at"]),
                    }
                    for event_type in Q5_EVENT_TYPES
                    if event_type in bucket
                },
                "other_event_types": sorted(
                    t for t in bucket if t not in Q5_EVENT_TYPES
                ),
            }
        )

    type_counts: Dict[str, int] = {}
    for item in events:
        event_type = str(item.get("event_type") or "")
        type_counts[event_type] = type_counts.get(event_type, 0) + 1

    complete = sum(1 for row in rows if row["complete"])
    return {
        "events_total": len(events),
        "users_total": len(rows),
        "users_complete": complete,
        "users_incomplete": len(rows) - complete,
        "event_type_counts": dict(sorted(type_counts.items())),
        "rows": rows,
    }


def render_text(summary: Dict[str, Any], source_label: str) -> str:
    lines: List[str] = []
    lines.append("Q5 三事件核对（只读，不修改任何数据）")
    lines.append("数据源：" + source_label)
    counts = "，".join(
        f"{name}={value}" for name, value in summary["event_type_counts"].items()
    ) or "（无事件）"
    lines.append(
        f"总事件数：{summary['events_total']} ｜ 核对用户："
        f"{summary['users_total']} ｜ 事件类型分布：{counts}"
    )
    lines.append("")
    if not summary["rows"]:
        lines.append("无可核对用户：usage_events 表中没有任何带 user_id 的事件。")
        lines.append("")
        lines.append("汇总：齐全 0 / 缺项 0 / 共 0 → 退出码 1（无证据可核对）")
        return "\n".join(lines)

    header = (
        f"{'user_id':<26}{'register':<12}{'resume_created':<18}"
        f"{'interview_completed':<22}结论"
    )
    lines.append(header)
    lines.append("-" * len(header))
    for row in summary["rows"]:
        cells = [
            "✓" if row["events"].get(event_type) else "-"
            for event_type in Q5_EVENT_TYPES
        ]
        verdict = "齐全" if row["complete"] else "缺 " + ",".join(row["missing"])
        lines.append(
            f"{row['user_id']:<26}{cells[0]:<12}{cells[1]:<18}{cells[2]:<22}{verdict}"
        )

    lines.append("")
    lines.append("明细（每个用户首次事件时间，UTC）：")
    for row in summary["rows"]:
        tag = "齐全" if row["complete"] else "缺项"
        lines.append(f"[{tag}] {row['user_id']}")
        if not row["events"]:
            lines.append("  （该用户没有任何事件）")
        for event_type, info in row["events"].items():
            suffix = "" if info["count"] == 1 else f"（共 {info['count']} 条）"
            lines.append(f"  {event_type:<22}{info['first_at']}{suffix}")
        if row["other_event_types"]:
            lines.append(
                "  其它事件类型（不计入 Q5 三事件）："
                + ",".join(row["other_event_types"])
            )

    lines.append("")
    code = EXIT_OK if summary["users_incomplete"] == 0 else EXIT_MISSING
    lines.append(
        f"汇总：齐全 {summary['users_complete']} / 缺项 "
        f"{summary['users_incomplete']} / 共 {summary['users_total']} "
        f"→ 退出码 {code}"
    )
    if code == EXIT_MISSING:
        lines.append(
            "提示：缺项用户不得计入五/3 有效用户；请补齐三事件后重跑。"
        )
    return "\n".join(lines)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Q5 三事件证据核对（只读；退出码 0 齐全 / 1 缺项 / 2 数据库不可读）"
    )
    parser.add_argument(
        "--database",
        default=None,
        help="覆盖 MYSQL_DATABASE 库名（默认读取 .env / 环境变量）",
    )
    parser.add_argument(
        "--user-id",
        action="append",
        dest="user_ids",
        default=None,
        help="只核对指定 user_id（可重复）；省略时核对全部用户",
    )
    parser.add_argument(
        "--json", action="store_true", help="以 JSON 输出汇总（便于脚本消费）"
    )
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    args = build_parser().parse_args(argv)
    try:
        settings = _resolve_settings(args.database)
        db = MySQLDatabase(settings, verify_schema=True)
        events = UsageEventStore(db).events()
        source = f"mysql://{settings.mysql_host}:{settings.mysql_port}/{settings.mysql_database}.usage_events"
    except StorageError as exc:
        print(f"[ERROR] 无法读取 MySQL 事件表：{exc}", file=sys.stderr)
        print("        按 fail-closed 语义不猜测、不重建，退出码 2。", file=sys.stderr)
        return EXIT_UNREADABLE

    summary = summarize(events, args.user_ids)
    if args.json:
        print(json.dumps(summary, ensure_ascii=False, indent=2))
    else:
        print(render_text(summary, source))

    if summary["users_total"] == 0:
        return EXIT_MISSING
    return EXIT_OK if summary["users_incomplete"] == 0 else EXIT_MISSING


if __name__ == "__main__":
    raise SystemExit(main())
