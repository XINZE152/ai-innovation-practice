"""R-03 AI 技能分析测试（D2-01，标准库 unittest）。

覆盖：正常分析 ≥3 条、JD 过短 422、LLM 不可用降级 degraded=true、未登录 401；
附加：404 岗位不存在、无关键词仍保底 ≥3 条、日志不记录 JD 原文、契约标注检查。
"""
from __future__ import annotations

import secrets
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.api.auth import dispatch, login_handler, register_handler
from app.api.skills import analyze_skills_handler
from app.core.errors import ErrorCode, SUCCESS_CODE
from app.core.security import ANONYMOUS_PRINCIPAL
from app.services.runtime import build_runtime
from tests.helpers import TempDataMixin

ROOT = Path(__file__).resolve().parents[2]

RICH_JD = (
    "负责大模型应用开发，要求熟悉 Python、PyTorch 与 Transformer，"
    "了解 RAG 检索增强生成与提示工程，具备 SQL 数据处理、Docker 服务部署"
    "与团队协作能力，参与算法设计、软件测试和持续集成流程。"
)
PLAIN_JD = "本岗位需要应聘者具备良好的职业素养，能够认真完成日常工作任务，并按要求提交工作总结与阶段性汇报材料。"


class R03SkillTests(TempDataMixin, unittest.TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.runtime = build_runtime(self.settings())

    def _principal(self):
        account = "u" + secrets.token_hex(4)
        dispatch(
            register_handler,
            {
                "account": account,
                "password": "Test2024pass",
                "display_name": "测试用户",
                "role": "student",
            },
            self.runtime.auth,
        )
        _, body = dispatch(
            login_handler,
            {"account": account, "password": "Test2024pass"},
            self.runtime.auth,
        )
        return self.runtime.tokens.verify(body["data"]["access_token"])

    # 1. 正常分析返回 ≥3 条
    def test_01_normal_analysis_returns_at_least_three(self) -> None:
        principal = self._principal()
        status, body = dispatch(
            analyze_skills_handler,
            {"jd_text": RICH_JD},
            principal,
            self.runtime.skills,
        )
        self.assertEqual(status, 200)
        self.assertEqual(body["code"], SUCCESS_CODE)
        data = body["data"]
        self.assertGreaterEqual(data["count"], 3)
        self.assertEqual(len(data["skills"]), data["count"])
        self.assertLessEqual(data["count"], 8)
        for tag in data["skills"]:
            self.assertTrue(tag["name"])
            self.assertIsInstance(tag["confidence"], float)
            self.assertIn(tag["source"], ("keyword", "generic", "llm"))
        self.assertEqual(data["provider"], "mock")
        self.assertTrue(data["degraded"])
        self.assertEqual(data["degraded_reason"], "default_mock_mode")
        self.assertTrue(data["pending_review"])
        self.assertIsNone(data["job_id"])

    # 2. JD 过短 422
    def test_02_short_jd_returns_422(self) -> None:
        principal = self._principal()
        status, body = dispatch(
            analyze_skills_handler,
            {"jd_text": "招 AI 实习生"},
            principal,
            self.runtime.skills,
        )
        self.assertEqual(status, 422)
        self.assertEqual(body["code"], ErrorCode.JD_TOO_SHORT.value)
        status, body = dispatch(
            analyze_skills_handler,
            {"jd_text": RICH_JD, "job_id": "not-a-job-id"},
            principal,
            self.runtime.skills,
        )
        self.assertEqual(status, 422)
        self.assertEqual(body["code"], ErrorCode.INVALID_PARAM.value)

    # 3. LLM 不可用 → 自动切 Mock，degraded=true，不返回 500
    def test_03_llm_unavailable_degrades_to_mock(self) -> None:
        # 情形 A：配置为 real 但凭证仍是 YOUR_ 占位
        runtime = build_runtime(
            self.settings(
                llm_provider="real",
                llm_api_key="YOUR_LLM_API_KEY",
                users_file=str(self.data_dir / "p_users.json"),
                jobs_file=str(self.data_dir / "p_jobs.json"),
            )
        )
        account = "u" + secrets.token_hex(4)
        dispatch(
            register_handler,
            {
                "account": account,
                "password": "Test2024pass",
                "display_name": "测试用户",
                "role": "student",
            },
            runtime.auth,
        )
        _, body = dispatch(
            login_handler,
            {"account": account, "password": "Test2024pass"},
            runtime.auth,
        )
        principal = runtime.tokens.verify(body["data"]["access_token"])
        self.assertFalse(runtime.skills.real_provider.available())
        status, body = dispatch(
            analyze_skills_handler,
            {"jd_text": RICH_JD},
            principal,
            runtime.skills,
        )
        self.assertEqual(status, 200)
        self.assertTrue(body["data"]["degraded"])
        self.assertEqual(
            body["data"]["degraded_reason"], "real_provider_unavailable"
        )
        self.assertGreaterEqual(body["data"]["count"], 3)

    # 4. 未登录 401
    def test_04_unauthenticated_returns_401(self) -> None:
        for principal in (None, ANONYMOUS_PRINCIPAL):
            status, body = dispatch(
                analyze_skills_handler,
                {"jd_text": RICH_JD},
                principal,
                self.runtime.skills,
            )
            self.assertEqual(status, 401)
            self.assertEqual(body["code"], ErrorCode.UNAUTHORIZED.value)

    # 附加：job_id 不存在 404
    def test_05_unknown_job_id_returns_404(self) -> None:
        principal = self._principal()
        status, body = dispatch(
            analyze_skills_handler,
            {"jd_text": RICH_JD, "job_id": "job_0000000000000000"},
            principal,
            self.runtime.skills,
        )
        self.assertEqual(status, 404)
        self.assertEqual(body["code"], ErrorCode.JOB_NOT_FOUND.value)

    # 附加：JD 无关键词仍保底 ≥3 条，且日志不记录 JD 原文
    def test_06_plain_jd_still_returns_three_and_logs_are_safe(self) -> None:
        principal = self._principal()
        with self.assertLogs("app.skills", level="INFO") as captured:
            status, body = dispatch(
                analyze_skills_handler,
                {"jd_text": PLAIN_JD},
                principal,
                self.runtime.skills,
            )
        self.assertEqual(status, 200)
        self.assertGreaterEqual(body["data"]["count"], 3)
        self.assertTrue(body["data"]["pending_review"])
        self.assertNotIn(PLAIN_JD, "\n".join(captured.output))

    # 附加：契约保留 T-02（Q8）标注
    def test_07_contract_marks_q8_dependency(self) -> None:
        contract = (ROOT / "docs" / "api" / "skills.md").read_text(encoding="utf-8")
        self.assertIn("POST /api/v1/skills/analyze", contract)
        self.assertIn("T-02", contract)
        self.assertIn("Q8", contract)
        self.assertIn("degraded", contract)
        self.assertIn("E_LLM_UNAVAILABLE", contract)


if __name__ == "__main__":
    unittest.main(verbosity=2)
