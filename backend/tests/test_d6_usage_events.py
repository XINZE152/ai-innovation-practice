"""D6-01：Q5 三事件埋点测试（register / resume_created / interview_completed）。

覆盖任务二.5 要求的四类场景：
1. 有效用户三事件齐全 → 导出 CSV 里该 user_id 三条事件都在，`q5_three_events_recorded=true`；
2. 埋点失败不阻断主流程（store 抛异常，注册 / 简历 / 面试仍返回成功）；
3. register 幂等（重复触发不写第二条）；resume_created 每份简历一条；
4. CSV 仍严格 5 列；三事件不齐时 `q5_three_events_recorded=false`（不夸大）。
"""
from __future__ import annotations

import csv
import io
import secrets
import sys
import threading
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.api.auth import dispatch, login_handler, register_handler
from app.api.interviews import answer_handler, create_interview_handler
from app.api.resumes import create_resume_handler
from app.api.usage import export_usage_handler
from app.services.auth_service import AuthService
from app.services.interview_service import InterviewService
from app.services.resume_service import ResumeService
from app.services.runtime import build_runtime
from app.services.usage_events import Q5_EVENT_TYPES, record_event
from app.services.usage_service import CSV_COLUMNS
from tests.helpers import TempDataMixin

VALID_RESUME = {
    "title": "张三 - AI 算法实习生",
    "summary": "熟悉 Python 与大模型应用开发，参与过课程级 RAG 项目，具备数据处理与团队协作经验。",
    "skills": ["Python", "PyTorch", "RAG", "SQL"],
    "projects": [
        {"title": "AI 面试系统", "description": "负责后端接口与模型接入。"},
    ],
    "education": "中国计量大学 人工智能专业",
}

# 长度 > 30 且含「数据」「%」→ 不触发追问，便于推进到 completed
LONG_ANSWER = (
    "我在课程项目里用 3 组对照实验验证效果，准确率从 82% 提升到 91%，"
    "数据来自真实项目日志与人工标注，并记录了失败样本的原因。"
)


class BrokenStore:
    """模拟埋点存储故障：写入必失败，用于验证「失败不阻断主流程」。"""

    def __init__(self) -> None:
        self.lock = threading.RLock()
        self.attempts = 0
        self.stored = 0

    def put(self, event):  # noqa: ANN001 - 仅测试替身
        self.attempts += 1
        raise OSError("simulated disk failure")

    def find(self, event_type, user_id):  # noqa: ANN001
        return None

    def events(self):
        return []

    def count(self) -> int:
        return 0


class D6UsageEventTests(TempDataMixin, unittest.TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.runtime = build_runtime(self.settings())

    # --- 夹具 ---

    def _register(self, role: str = "student", service=None):
        service = service or self.runtime.auth
        account = "u" + secrets.token_hex(5)
        status, body = dispatch(
            register_handler,
            {"account": account, "password": "Test2024pass",
             "display_name": "D6 测试", "role": role},
            service,
        )
        self.assertEqual(status, 201, body)
        _, login = dispatch(
            login_handler,
            {"account": account, "password": "Test2024pass"},
            service,
        )
        self.assertEqual(login["code"], "OK", login)
        return (
            account,
            login["data"]["user"]["user_id"],
            self.runtime.tokens.verify(login["data"]["access_token"]),
        )

    def _create_resume(self, principal, service=None) -> str:
        service = service or self.runtime.resumes
        status, body = dispatch(
            create_resume_handler, VALID_RESUME, principal, service
        )
        self.assertEqual(status, 201, body)
        return body["data"]["resume"]["resume_id"]

    def _complete_interview(self, principal, service=None):
        """创建面试并逐题作答直到状态机进入 completed，返回最后一次响应。"""
        service = service or self.runtime.interviews
        status, body = dispatch(
            create_interview_handler, {"resume_id": None}, principal, service
        )
        self.assertEqual(status, 201, body)
        interview_id = body["data"]["interview"]["interview_id"]
        for _ in range(12):
            data = body["data"]
            if data["interview"]["state"] == "completed":
                return interview_id, body
            next_question = data.get("next_question")
            self.assertIsNotNone(next_question, "未完成却无待答问题")
            status, body = dispatch(
                answer_handler,
                interview_id,
                {"question_id": next_question["question_id"],
                 "answer_text": LONG_ANSWER},
                principal,
                service,
            )
            self.assertEqual(status, 200, body)
        self.fail("面试在 12 次作答内未进入 completed")

    def _export(self):
        _, _, teacher = self._register("teacher")
        status, body = dispatch(
            export_usage_handler, teacher, self.runtime.usage_export
        )
        self.assertEqual(status, 200, body)
        return body["data"]

    # 1. 三事件齐全 + CSV 断言
    def test_01_three_events_complete_then_flag_true(self) -> None:
        _, user_id, student = self._register("student")
        self._create_resume(student)
        interview_id, done = self._complete_interview(student)
        self.assertEqual(done["data"]["interview"]["state"], "completed")
        self.assertIsNone(done["data"]["next_question"])

        data = self._export()
        rows = list(csv.reader(io.StringIO(data["csv"])))
        self.assertEqual(rows[0], list(CSV_COLUMNS))
        mine = [row for row in rows[1:] if row[2] == user_id]
        self.assertEqual(
            sorted(row[1] for row in mine), sorted(Q5_EVENT_TYPES),
            f"该用户事件不齐：{mine}",
        )
        # 严格 5 列，不因埋点新增列
        for row in rows[1:]:
            self.assertEqual(len(row), len(CSV_COLUMNS))
        self.assertTrue(data["q5_three_events_recorded"])
        self.assertIn("interview_completed", data["event_types"])
        self.assertIn("resume_created", data["event_types"])
        self.assertIn("register", data["event_types"])
        # 事件不携带音频 / 转写 / 简历正文 / 密钥
        for forbidden in ("RAW_AUDIO", "转写文本", "简历正文", "<html>",
                          "password_hash", "access_token", "api_key", "SECRET"):
            self.assertNotIn(forbidden, data["csv"])
        print("D6 three events:", {"user_id": user_id,
                                   "rows": len(mine),
                                   "types": data["event_types"],
                                   "flag": data["q5_three_events_recorded"],
                                   "interview_id": interview_id[:12]})

    # 2. 埋点失败不阻断主流程
    def test_02_write_failure_does_not_block_business(self) -> None:
        broken = BrokenStore()
        settings = self.runtime.settings

        broken_auth = AuthService(settings, events=broken)
        _, user_id, student = self._register("student", service=broken_auth)
        self.assertTrue(user_id.startswith("usr_"))

        broken_resumes = ResumeService(settings, events=broken)
        resume_id = self._create_resume(student, service=broken_resumes)
        self.assertTrue(resume_id.startswith("res_"))

        broken_interviews = InterviewService(settings, events=broken)
        _, done = self._complete_interview(student, service=broken_interviews)
        self.assertEqual(done["data"]["interview"]["state"], "completed")

        # 埋点确实尝试写过（每次都被 BrokenStore 抛错吞掉），但没有一条落库
        self.assertGreaterEqual(broken.attempts, 3)
        self.assertEqual(broken.stored, 0)
        self.assertEqual(broken.count(), 0)
        print("D6 usage write failure:", {"attempts": broken.attempts,
                                          "stored": broken.stored})

    # 3. register 幂等
    def test_03_register_event_is_idempotent(self) -> None:
        _, user_id, _ = self._register("student")
        store = self.runtime.usage_export._events

        def count_register() -> int:
            return len([
                item for item in store.events()
                if item.get("event_type") == "register"
                and item.get("user_id") == user_id
            ])

        self.assertEqual(count_register(), 1)
        # 直接重复触发（模拟重复埋点 / 重放），不应写第二条
        self.runtime.auth.record_register_event(user_id)
        self.runtime.auth.record_register_event(user_id)
        self.assertEqual(count_register(), 1)
        # 同一 user_id 换其它事件类型不受影响
        self.assertIsNotNone(
            record_event(store, "resume_created", user_id, "ok")
        )
        self.assertEqual(count_register(), 1)

    # 4. resume_created 每份简历一条（允许多条）
    def test_04_resume_created_written_per_resume(self) -> None:
        _, user_id, student = self._register("student")
        self._create_resume(student)
        self._create_resume(student)
        store = self.runtime.usage_export._events
        created = [
            item for item in store.events()
            if item.get("event_type") == "resume_created"
            and item.get("user_id") == user_id
        ]
        self.assertEqual(len(created), 2)

    # 5. 三事件不齐时 flag 为 false，CSV 仍严格 5 列
    def test_05_flag_false_when_incomplete(self) -> None:
        _, user_id, student = self._register("student")
        self._create_resume(student)  # 无面试完成事件
        data = self._export()
        self.assertFalse(data["q5_three_events_recorded"])
        rows = list(csv.reader(io.StringIO(data["csv"])))
        self.assertEqual(rows[0], list(CSV_COLUMNS))
        for row in rows[1:]:
            self.assertEqual(len(row), len(CSV_COLUMNS))
        self.assertTrue(any(row[2] == user_id for row in rows[1:]))


if __name__ == "__main__":
    unittest.main(verbosity=2)
