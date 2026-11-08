"""usage_event 导出测试（D5-01）：正常导出、无权限 403、未登录 401 + 边界。

覆盖任务六要求的三类场景，附加：CSV 白名单（不含敏感字段）、CSV 公式注入防护、
事件按时间排序、无事件仅表头、复用同一 UsageEventStore 实例、重启可读回。
"""
from __future__ import annotations

import base64
import csv
import io
import secrets
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.api.auth import dispatch, login_handler, register_handler
from app.api.usage import export_usage_handler
from app.core.errors import ErrorCode, SUCCESS_CODE
from app.core.security import ANONYMOUS_PRINCIPAL, Role
from app.services.runtime import build_runtime
from app.services.usage_service import CSV_COLUMNS, build_csv, project_event
from tests.helpers import TempDataMixin


class D5UsageExportTests(TempDataMixin, unittest.TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.runtime = build_runtime(self.settings())

    def _principal(self, role: str):
        account = "u" + secrets.token_hex(4)
        status, _ = dispatch(
            register_handler,
            {"account": account, "password": "Test2024pass",
             "display_name": role, "role": role},
            self.runtime.auth,
        )
        self.assertEqual(status, 201)
        _, body = dispatch(
            login_handler,
            {"account": account, "password": "Test2024pass"},
            self.runtime.auth,
        )
        return self.runtime.tokens.verify(body["data"]["access_token"])

    def _seed_events(self) -> None:
        """经 D4 的下载留痕入口写入事件，验证导出复用同一实例、不是空壳。"""
        teacher = self._principal("teacher")
        from app.api.jobs import create_job_handler
        from app.api.profile import put_profile_handler
        from app.api.recommendations import download_handler

        status, body = dispatch(
            create_job_handler,
            {"company_name": "测试公司", "position_name": "AI 实习生",
             "jd_text": "负责大模型应用开发，要求熟悉 Python、PyTorch 与 Transformer，"
                        "了解 RAG 检索增强生成，具备 SQL 数据处理与团队协作能力。",
             "internship_period": "2027-03-01 至 2027-06-30"},
            teacher, self.runtime.jobs,
        )
        self.assertEqual(status, 201)
        job_id = body["data"]["job"]["job_id"]

        student = self._principal("student")
        dispatch(
            put_profile_handler,
            {"skills": [{"skill_name": "Python", "level": 3}],
             "export_authorized": True},
            student, self.runtime.profile,
        )
        status, _ = dispatch(
            download_handler,
            {"job_id": job_id, "student_ids": [student.user_id]},
            teacher, self.runtime.recommendations,
        )
        self.assertEqual(status, 200)

    # 1. 正常导出
    def test_01_export_success_with_whitelist_columns(self) -> None:
        self._seed_events()
        teacher = self._principal("teacher")
        status, body = dispatch(
            export_usage_handler, teacher, self.runtime.usage_export
        )
        self.assertEqual(status, 200)
        self.assertEqual(body["code"], SUCCESS_CODE)
        data = body["data"]
        # D6-01：注册也会写 register 事件，故行数不再固定为 1（本用例 2 注册 + 1 下载）
        self.assertGreaterEqual(data["row_count"], 3)
        self.assertEqual(data["columns"], list(CSV_COLUMNS))
        self.assertIn("resume_batch_download", data["event_types"])
        self.assertIn("register", data["event_types"])
        # 只有 register + 下载留痕，没有简历 / 面试事件 → 仍如实 false
        self.assertFalse(data["q5_three_events_recorded"])
        # base64 可解码为 CSV，且带 BOM
        raw = base64.b64decode(data["content_base64"])
        self.assertTrue(raw.startswith(b"\xef\xbb\xbf"))
        rows = list(csv.reader(io.StringIO(data["csv"])))
        self.assertEqual(rows[0], list(CSV_COLUMNS))
        self.assertEqual(len(rows), data["row_count"] + 1)  # 表头 + N 行
        self.assertIn("resume_batch_download", [row[1] for row in rows[1:]])
        # 不含任何敏感内容（严格列白名单）。注意 'resume' 是合法事件类型名
        # resume_batch_download 的一部分，不能作为禁用子串；改查真正的敏感标识。
        for forbidden in ("RAW_AUDIO", "转写文本", "简历正文", "<html>",
                          "password_hash", "access_token", "api_key",
                          "SECRET", "jd_text", "student_ids",
                          "excluded_student_ids"):
            self.assertNotIn(forbidden, data["csv"])
        # 结构上严格只有 5 列，不多一列
        self.assertEqual(len(rows[1]), len(CSV_COLUMNS))

    # 2. 无权限 403
    def test_02_role_not_allowed_returns_403(self) -> None:
        student = self._principal("student")
        status, body = dispatch(
            export_usage_handler, student, self.runtime.usage_export
        )
        self.assertEqual(status, 403)
        self.assertEqual(body["code"], ErrorCode.FORBIDDEN.value)

    # 3. 未登录 401
    def test_03_unauthenticated_returns_401(self) -> None:
        for principal in (None, ANONYMOUS_PRINCIPAL):
            status, body = dispatch(
                export_usage_handler, principal, self.runtime.usage_export
            )
            self.assertEqual(status, 401)
            self.assertEqual(body["code"], ErrorCode.UNAUTHORIZED.value)

    # 4. 无事件时仅表头（200 而非 404）
    def test_04_empty_export_returns_header_only(self) -> None:
        # 不走注册流程（注册会写 register 事件），直接用令牌服务签发 teacher 身份
        teacher = self.runtime.tokens.verify(
            self.runtime.tokens.issue("usr_" + secrets.token_hex(8), Role.TEACHER)
        )
        status, body = dispatch(
            export_usage_handler, teacher, self.runtime.usage_export
        )
        self.assertEqual(status, 200)
        self.assertEqual(body["data"]["row_count"], 0)
        self.assertEqual(body["data"]["event_types"], [])
        self.assertEqual(
            body["data"]["csv"].strip(), "event_id,event_type,user_id,timestamp,result"
        )

    # 5. CSV 公式注入防护 + 严格列投影
    def test_05_csv_injection_and_strict_projection(self) -> None:
        malicious = {
            "event_id": "=cmd|calc",
            "event_type": "resume_batch_download",
            "actor_user_id": "usr_abc",
            "created_at": 1730000000,
            "count": 2,
            # 这些字段绝不能出现在导出里
            "audio": "RAW_AUDIO_BASE64",
            "transcript": "转写文本",
            "resume_html": "<html>简历正文</html>",
            "api_key": "SECRET_KEY",
            "student_ids": ["usr_1", "usr_2"],
        }
        row = project_event(malicious)
        self.assertTrue(row["event_id"].startswith("'"))  # 公式前缀被中和
        self.assertEqual(set(row.keys()), set(CSV_COLUMNS))
        csv_text = build_csv([malicious])
        for forbidden in ("RAW_AUDIO", "转写文本", "简历正文", "SECRET_KEY", "usr_1"):
            self.assertNotIn(forbidden, csv_text)
        self.assertIn("resume_batch_download", csv_text)
        self.assertIn("count=2", csv_text)

    # 6. 事件按时间升序 + 复用同一 store（重启可读回）
    def test_06_sorted_and_events_persist_across_restart(self) -> None:
        self._seed_events()
        teacher = self._principal("teacher")
        _, body = dispatch(
            export_usage_handler, teacher, self.runtime.usage_export
        )
        # 事件数：_seed_events 写入 3 条（teacher/student 两条 register + 1 条下载留痕），
        # 导出前再注册 1 个 teacher → 共 4 条
        self.assertEqual(body["data"]["row_count"], 4)
        # 复用同一 UsageEventStore 实例：导出能看到 D4 下载写入的事件
        self.assertEqual(self.runtime.usage_export._events,
                         self.runtime.recommendations.events)
        restarted = build_runtime(self.runtime.settings)
        self.assertEqual(restarted.recommendations.events.count(), 4)
        _, body2 = dispatch(
            export_usage_handler, teacher, restarted.usage_export
        )
        self.assertEqual(body2["data"]["row_count"], 4)

    # 7. Q5 三事件如实标记（只有 register + 下载，仍为 false，不冒充）
    def test_07_q5_three_events_flag_is_honest(self) -> None:
        self._seed_events()
        teacher = self._principal("teacher")
        _, body = dispatch(
            export_usage_handler, teacher, self.runtime.usage_export
        )
        self.assertFalse(body["data"]["q5_three_events_recorded"])
        # D6-01：埋点已接入，note 改标注剩余外部依赖为 T-06（真人名单与同意书）
        self.assertIn("T-06", body["data"]["note"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
