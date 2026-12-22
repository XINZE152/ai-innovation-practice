"""D7-01 / MYSQL-MIGRATION-01：取证支持脚本 `backend/scripts/verify_q5_evidence.py` 测试。"""
from __future__ import annotations

import importlib.util
import secrets
import sys
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "backend"))

from app.api.auth import dispatch as auth_dispatch, login_handler, register_handler
from app.api.interviews import answer_handler, create_interview_handler
from app.api.resumes import create_resume_handler
from app.services.db import MySQLDatabase
from app.services.runtime import build_runtime
from app.services.storage import MySQLTableStore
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
    spec = importlib.util.spec_from_file_location("verify_q5_evidence", SCRIPT_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)  # type: ignore[union-attr]
    return module


SCRIPT = load_script()


class VerifyScriptTests(TempDataMixin, unittest.TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.cfg = self.settings()
        self.db_name = self.cfg.mysql_database

    def _write_events(self, rows):
        store = MySQLTableStore(MySQLDatabase(self.cfg), "usage_events")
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
        return SCRIPT.main(["--database", self.db_name, *extra])

    def test_01_complete_user_returns_zero(self) -> None:
        self._write_events([("usr_" + "a" * 16, t) for t in Q5_EVENT_TYPES])
        self.assertEqual(self._main(), 0)
        summary = SCRIPT.summarize(SCRIPT.load_events(self.db_name))
        self.assertEqual(summary["users_total"], 1)
        self.assertEqual(summary["users_complete"], 1)
        self.assertEqual(summary["users_incomplete"], 0)

    def test_02_missing_event_returns_one(self) -> None:
        user_id = "usr_" + "b" * 16
        self._write_events([(user_id, "register"), (user_id, "resume_created")])
        self.assertEqual(self._main(), 1)
        summary = SCRIPT.summarize(SCRIPT.load_events(self.db_name))
        self.assertEqual(summary["rows"][0]["missing"], ["interview_completed"])
        text = SCRIPT.render_text(summary, self.db_name)
        self.assertIn("缺 interview_completed", text)

    def test_03_nonexistent_database_returns_two(self) -> None:
        self.assertEqual(
            SCRIPT.main(["--database", "nonexistent_q5_db_999"]), 2
        )

    def test_04_user_filter_reports_unknown_user(self) -> None:
        known = "usr_" + "c" * 16
        unknown = "usr_" + "d" * 16
        self._write_events([(known, t) for t in Q5_EVENT_TYPES])
        self.assertEqual(self._main("--user-id", known), 0)
        self.assertEqual(self._main("--user-id", known, "--user-id", unknown), 1)

    def test_05_real_business_chain_verified_complete(self) -> None:
        rt = build_runtime(self.cfg)
        account = "q5_" + secrets.token_hex(4)
        st, reg = auth_dispatch(
            register_handler,
            {
                "account": account,
                "password": "Test2026pass",
                "display_name": "核对同学",
                "role": "student",
            },
            rt.auth,
        )
        self.assertEqual(st, 201)
        user_id = reg["data"]["user"]["user_id"]
        _, login = auth_dispatch(
            login_handler,
            {"account": account, "password": "Test2026pass"},
            rt.auth,
        )
        principal = rt.tokens.verify(login["data"]["access_token"])
        st, res = auth_dispatch(create_resume_handler, RESUME, principal, rt.resumes)
        self.assertEqual(st, 201)
        resume_id = res["data"]["resume"]["resume_id"]
        st, itv = auth_dispatch(
            create_interview_handler, {"resume_id": resume_id}, principal, rt.interviews
        )
        self.assertEqual(st, 201)
        itv_id = itv["data"]["interview"]["interview_id"]
        state = itv["data"]["interview"]["state"]
        next_q = itv["data"]["next_question"]
        while state != "completed" and next_q:
            st, ans = auth_dispatch(
                answer_handler,
                itv_id,
                {"question_id": next_q["question_id"], "answer_text": LONG_ANSWER},
                principal,
                rt.interviews,
            )
            self.assertEqual(st, 200)
            state = ans["data"]["interview"]["state"]
            next_q = ans["data"]["next_question"]
        self.assertEqual(self._main("--user-id", user_id, "--json"), 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
