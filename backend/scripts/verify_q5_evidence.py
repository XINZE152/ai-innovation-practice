#!/usr/bin/env python
"""Q5 三事件证据核对（D7-01）—— 只读脚本，不修改任何数据。

用途：D7/D8 真人取证前后，核对 `usage_events.json` 里每位（拟）有效用户是否
完成 Q5 定义的三个事件：`register` → `resume_created` → `interview_completed`。
有效用户定义见 `docs/需求基线.md` §4，事件字段白名单见 `docs/api/usage.md` §0.1。

只读保证：
- 通过业务层同一个 `UsageEventStore` 读取（其底层 `JsonKVStore._load()` 只读文件，
  不落盘）；本脚本不调用任何写方法，也不创建临时文件。
- 只打印 `user_id` 与事件类型 / 时间戳，**不打印**音频、转写文本、简历正文、
  JD 原文、账号、密钥。

退出码（供 `docs/取证操作清单.md` 的核对步骤直接引用）：
- 0：所有被核对用户三事件齐全；
- 1：存在缺项（含「指定用户完全没有事件」与「文件存在但无任何事件」）；
- 2：事件文件不存在、损坏或结构不合法（fail-closed 语义与运行期一致）。

示例：
  python backend/scripts/verify_q5_evidence.py
  python backend/scripts/verify_q5_evidence.py --usage-events backend/.data/usage_events.json
  python backend/scripts/verify_q5_evidence.py --user-id usr_ab12... --user-id usr_cd34...
  python backend/scripts/verify_q5_evidence.py --json
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT / "backend") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "backend"))

from app.services.storage import StorageCorruptedError  # noqa: E402
from app.services.usage_events import Q5_EVENT_TYPES, UsageEventStore  # noqa: E402

DEFAULT_EVENTS_FILE = "backend/.data/usage_events.json"
EXIT_OK = 0
EXIT_MISSING = 1
EXIT_UNREADABLE = 2


def _iso(timestamp: Any) -> str:
    """Unix 秒 → ISO 8601 UTC；异常值原样返回字符串，不抛异常。"""
    try:
        return datetime.fromtimestamp(
            int(timestamp), tz=timezone.utc
        ).strftime("%Y-%m-%dT%H:%M:%SZ")
    except (TypeError, ValueError, OSError, OverflowError):
        return str(timestamp)


def load_events(path: Path) -> List[Dict[str, Any]]:
    """读取事件列表。文件不存在 / 损坏 / 结构不合法 → 分别抛对应异常。"""
    if not path.is_file():
        raise FileNotFoundError(str(path))
    # 复用业务层同一个事件存储类（不另写解析逻辑，避免格式分叉）
    return UsageEventStore(str(path)).events()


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
        # 同一类型多次出现（多份简历 / 多场面试）只记首次时间，且保留计数
        entry = bucket.setdefault(event_type, {"first_at": item.get("created_at"),
                                               "count": 0})
        entry["count"] += 1

    candidates = list(user_ids) if user_ids else sorted(by_user)
    rows: List[Dict[str, Any]] = []
    for user_id in candidates:
        bucket = by_user.get(user_id, {})
        present = [t for t in Q5_EVENT_TYPES if t in bucket]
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
                # 该用户是否还有白名单之外的其它事件类型（如下载留痕）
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


def render_text(summary: Dict[str, Any], events_path: str) -> str:
    """可读汇总表 + 每位用户的时间戳明细。"""
    lines: List[str] = []
    lines.append("Q5 三事件核对（只读，不修改任何数据）")
    lines.append("事件文件：" + events_path)
    counts = "，".join(
        f"{name}={value}" for name, value in summary["event_type_counts"].items()
    ) or "（无事件）"
    lines.append(
        f"总事件数：{summary['events_total']} ｜ 核对用户："
        f"{summary['users_total']} ｜ 事件类型分布：{counts}"
    )
    lines.append("")
    if not summary["rows"]:
        lines.append("无可核对用户：事件文件中没有任何带 user_id 的事件。")
        lines.append("")
        lines.append("汇总：齐全 0 / 缺项 0 / 共 0 → 退出码 1（无证据可核对）")
        return "\n".join(lines)

    header = f"{'user_id':<26}{'register':<12}{'resume_created':<18}" \
             f"{'interview_completed':<22}结论"
    lines.append(header)
    lines.append("-" * len(header))
    for row in summary["rows"]:
        cells = []
        for event_type in Q5_EVENT_TYPES:
            hit = row["events"].get(event_type)
            cells.append("✓" if hit else "-")
        verdict = "齐全" if row["complete"] else "缺 " + ",".join(row["missing"])
        lines.append(
            f"{row['user_id']:<26}{cells[0]:<12}{cells[1]:<18}{cells[2]:<22}"
            f"{verdict}"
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
            "提示：缺项用户不得计入五/3 有效用户；请按 docs/取证操作清单.md 补齐后重跑。"
        )
    return "\n".join(lines)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Q5 三事件证据核对（只读；退出码 0 齐全 / 1 缺项 / 2 文件不可读）"
    )
    parser.add_argument(
        "--usage-events",
        default=DEFAULT_EVENTS_FILE,
        help=f"usage_events.json 路径（默认 {DEFAULT_EVENTS_FILE}，相对仓库根）",
    )
    parser.add_argument(
        "--user-id",
        action="append",
        dest="user_ids",
        default=None,
        help="只核对指定 user_id（可重复）；省略时核对事件文件中出现的全部用户",
    )
    parser.add_argument(
        "--json", action="store_true", help="以 JSON 输出汇总（便于脚本消费）"
    )
    return parser


def resolve_events_path(raw: str) -> Path:
    path = Path(raw)
    return path if path.is_absolute() else REPO_ROOT / path


def main(argv: Optional[Sequence[str]] = None) -> int:
    # Windows PowerShell 子进程默认可能使用 GBK，打印 ✓ 等符号前强制切到 UTF-8
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    args = build_parser().parse_args(argv)
    path = resolve_events_path(args.usage_events)
    try:
        events = load_events(path)
    except FileNotFoundError:
        print(f"[ERROR] 事件文件不存在：{args.usage_events}", file=sys.stderr)
        print("        取证尚未产生数据或路径有误，退出码 2。", file=sys.stderr)
        return EXIT_UNREADABLE
    except StorageCorruptedError as exc:
        print(f"[ERROR] 事件文件损坏或结构不合法：{exc}", file=sys.stderr)
        print("        按 fail-closed 语义不猜测、不重建，退出码 2。", file=sys.stderr)
        return EXIT_UNREADABLE

    summary = summarize(events, args.user_ids)
    if args.json:
        print(json.dumps(summary, ensure_ascii=False, indent=2))
    else:
        print(render_text(summary, args.usage_events))

    if summary["users_total"] == 0:
        return EXIT_MISSING
    return EXIT_OK if summary["users_incomplete"] == 0 else EXIT_MISSING


if __name__ == "__main__":
    raise SystemExit(main())
