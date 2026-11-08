"""D7-01：取证支持脚本 `backend/scripts/verify_q5_evidence.py` 的测试。

脚本职责：只读核对每位用户 Q5 三事件（register / resume_created /
interview_completed）是否齐全，退出码 0 齐全 / 1 缺项 / 2 文件不可读。

本文件覆盖：
- 三事件齐全 → 0；缺一项 → 1（并在文本里点名缺哪类）；
- 文件不存在 / JSON 损坏 / 结构不合法 → 2（fail-closed，不猜测、不重建）；
- `--user-id` 过滤：未出现在事件里的用户按「缺项」报告；
- 只读：运行前后事件文件字节完全一致、目录内不新增文件；
- 与真实业务链路对齐：注册 → 简历 → 面试走完后脚本判定齐全。
"""
from __future__ import annotations

import hashlib
import importlib.util
import secrets
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "backend"))

from app.api.auth import dispatch as auth_dispatch, login_handler, register_handler
from app.api.interviews import answer_handler, create_interview_handler
from app.api.resumes import create_resume_handler
from app.services.runtime import build_runtime
from app.services.storage import JsonKVStore
from app.services.usage_events import Q5_EVENT_TYPES
from tests.helpers import TempDataMixin

SCRIPT_PATH = REPO_ROOT / "backend" / "scripts" / "verify_q5_evidence.py"

RESUME = {
    "title": "张三 - AI 算法实习生",
    "summary": "熟悉 Python 与大模型应用开发，参与过课程级 RAG 项目。",
    "skills": ["Python", "RAG"],
    "projects": [{"title": "AI 面试系统", "description": "负责后端接口。"}],
    "education": "中国计量大学 人工智能专业",
}
LONG_ANSWER = (
    "我在课程项目里用 3 组对照实验验证效果，准确率从 82% 提升到 91%，"
    "数据来自真实项目日志与人工标注。"
)


def load_script():
    """按文件路径加载脚本模块（scripts/ 不是包，不能用 import 语句）。"""
    spec = importlib.util.spec_from_file_location("verify_q5_evidence", SCRIPT_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)  # type: ignore[union-attr]
    return module


SCRIPT = load_script()


class VerifyScriptTests(TempDataMixin, unittest.TestCase):
    def setUp(self) -> None:
        super().setUp()  # TempDataMixin：临时数据目录 + self.data_dir
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dir = Path(self._tmp.name)
        self.events_file = self.dir / "usage_events.json"

    def _write_events(self, rows):
        """rows: [(user_id, event_type)]，按顺序写入，时间递增。"""
        store = JsonKVStore(str(self.events_file), "usage_events")
        for index, (user_id, event_type) in enumerate(rows):
            store.put(
                "evt_" + f"{index:016x}",
                {
                    "event_id": "evt_" + f"{index:016x}",
                    "event_type": event_type,
                    "user_id": user_id,
                    "created_at": 1_800_000_000 + index * 60,
                    "result": "ok",
                },
            )

    def _main(self, *extra):
        return SCRIPT.main(["--usage-events", str(self.events_file), *extra])

    # 1. 三事件齐全 → 0
    def test_01_complete_user_returns_zero(self) -> None:
        self._write_events([("usr_" + "a" * 16, t) for t in Q5_EVENT_TYPES])
        self.assertEqual(self._main(), 0)
        summary = SCRIPT.summarize(
            SCRIPT.load_events(self.events_file)
        )
        self.assertEqual(summary["users_total"], 1)
        self.assertEqual(summary["users_complete"], 1)
        self.assertEqual(summary["users_incomplete"], 0)
        row = summary["rows"][0]
        self.assertTrue(row["complete"])
        self.assertEqual(sorted(row["events"]), sorted(Q5_EVENT_TYPES))
        for info in row["events"].values():
            self.assertTrue(info["first_at"].endswith("Z"))

    # 2. 缺一项 → 1，且点名缺的是哪一类
    def test_02_missing_event_returns_one(self) -> None:
        user_id = "usr_" + "b" * 16
        self._write_events([(user_id, "register"), (user_id, "resume_created")])
        self.assertEqual(self._main(), 1)
        summary = SCRIPT.summarize(SCRIPT.load_events(self.events_file))
        self.assertEqual(summary["rows"][0]["missing"], ["interview_completed"])
        text = SCRIPT.render_text(summary, str(self.events_file))
        self.assertIn("缺 interview_completed", text)
        self.assertIn("退出码 1", text)

    # 3. 文件不存在 → 2
    def test_03_absent_file_returns_two(self) -> None:
        self.assertFalse(self.events_file.exists())
        self.assertEqual(self._main(), 2)

    # 4. 损坏 / 结构不合法 → 2（fail-closed）
    def test_04_corrupt_file_returns_two(self) -> None:
        self.events_file.write_text("{not json", encoding="utf-8")
        self.assertEqual(self._main(), 2)
        # 结构不合法（缺 collection）同样 2
        self.events_file.write_text('{"version": 1, "other": {}}', encoding="utf-8")
        self.assertEqual(self._main(), 2)

    # 5. --user-id 过滤：未出现的用户按缺项报告
    def test_05_user_filter_reports_unknown_user(self) -> None:
        known = "usr_" + "c" * 16
        unknown = "usr_" + "d" * 16
        self._write_events([(known, t) for t in Q5_EVENT_TYPES])
        self.assertEqual(self._main("--user-id", known), 0)
        self.assertEqual(self._main("--user-id", known, "--user-id", unknown), 1)
        summary = SCRIPT.summarize(
            SCRIPT.load_events(self.events_file), [known, unknown]
        )
        self.assertEqual(summary["users_total"], 2)
        self.assertEqual(summary["users_complete"], 1)
        row = next(r for r in summary["rows"] if r["user_id"] == unknown)
        self.assertEqual(row["events"], {})
        self.assertEqual(row["missing"], list(Q5_EVENT_TYPES))

    # 6. 只读：文件字节不变、目录不新增文件
    def test_06_script_is_read_only(self) -> None:
        self._write_events([("usr_" + "e" * 16, t) for t in Q5_EVENT_TYPES])
        before = hashlib.sha256(self.events_file.read_bytes()).hexdigest()
        listing_before = sorted(p.name for p in self.dir.iterdir())
        self.assertEqual(self._main(), 0)
        self.assertEqual(self._main("--json"), 0)
        after = hashlib.sha256(self.events_file.read_bytes()).hexdigest()
        self.assertEqual(before, after, "脚本修改了事件文件")
        self.assertEqual(sorted(p.name for p in self.dir.iterdir()),
                         listing_before, "脚本在目录内产生了新文件")
        self.assertFalse((self.dir / "usage_events.json.tmp").exists())

    # 7. 与真实业务链路对齐：三事件由业务节点产生后脚本判定齐全
    def test_07_real_pipeline_produces_complete_evidence(self) -> None:
        runtime = build_runtime(self.settings())
        account = "v" + secrets.token_hex(4)
        status, body = auth_dispatch(register_handler, {
            "account": account, "password": "Test2024pass",
            "display_name": "脚本自检", "role": "student",
        }, runtime.auth)
        self.assertEqual(status, 201, body)
        _, login = auth_dispatch(
            login_handler,
            {"account": account, "password": "Test2024pass"},
            runtime.auth,
        )
        principal = runtime.tokens.verify(login["data"]["access_token"])
        user_id = login["data"]["user"]["user_id"]

        status, body = auth_dispatch(
            create_resume_handler, RESUME, principal, runtime.resumes
        )
        self.assertEqual(status, 201, body)

        status, body = auth_dispatch(
            create_interview_handler, {"resume_id": None}, principal,
            runtime.interviews,
        )
        self.assertEqual(status, 201, body)
        interview_id = body["data"]["interview"]["interview_id"]
        for _ in range(12):
            data = body["data"]
            if data["interview"]["state"] == "completed":
                break
            status, body = auth_dispatch(
                answer_handler, interview_id,
                {"question_id": data["next_question"]["question_id"],
                 "answer_text": LONG_ANSWER},
                principal, runtime.interviews,
            )
            self.assertEqual(status, 200, body)
        self.assertEqual(body["data"]["interview"]["state"], "completed")

        exit_code = SCRIPT.main(
            ["--usage-events", runtime.settings.usage_events_file, "--json"]
        )
        self.assertEqual(exit_code, 0)
        summary = SCRIPT.summarize(
            SCRIPT.load_events(Path(runtime.settings.usage_events_file))
        )
        self.assertEqual(summary["users_complete"], 1)
        self.assertTrue(summary["rows"][0]["complete"])
        self.assertEqual(summary["rows"][0]["user_id"], user_id)
        print("D7 verify script:", {
            "user_id": user_id,
            "complete": summary["rows"][0]["complete"],
            "types": summary["event_type_counts"],
            "exit_code": exit_code,
        })


if __name__ == "__main__":
    unittest.main(verbosity=2)
