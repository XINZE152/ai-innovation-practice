"""R-02 企业需求录入测试（D2-01，标准库 unittest）。

覆盖：正常创建、三类角色各一条、非法参数 422、重复创建 409、未登录 401；
附加：角色不允 403、仅查询本人记录、JSON 持久化重启。
"""
from __future__ import annotations

import secrets
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.api.auth import dispatch, login_handler, register_handler
from app.api.jobs import create_job_handler, mine_jobs_handler
from app.core.errors import ErrorCode, SUCCESS_CODE
from app.core.security import ANONYMOUS_PRINCIPAL
from app.services.runtime import build_runtime
from tests.helpers import TempDataMixin

VALID_JOB = {
    "company_name": "某科技有限公司",
    "position_name": "AI 算法实习生",
    "jd_text": (
        "负责大模型应用开发，要求熟悉 Python、PyTorch 与 Transformer，"
        "了解 RAG 检索增强生成，具备 SQL 数据处理与团队协作能力，"
        "参与算法设计与服务部署，并撰写相关技术文档。"
    ),
    "internship_period": "2027-03-01 至 2027-06-30",
}


class R02JobTests(TempDataMixin, unittest.TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.runtime = build_runtime(self.settings())

    def _principal(self, role: str = "student"):
        account = "u" + secrets.token_hex(4)
        status, _ = dispatch(
            register_handler,
            {
                "account": account,
                "password": "Test2024pass",
                "display_name": "测试用户",
                "role": role,
            },
            self.runtime.auth,
        )
        self.assertEqual(status, 201)
        status, body = dispatch(
            login_handler,
            {"account": account, "password": "Test2024pass"},
            self.runtime.auth,
        )
        self.assertEqual(status, 200)
        return self.runtime.tokens.verify(body["data"]["access_token"])

    # 1. 正常创建
    def test_01_create_job_success(self) -> None:
        principal = self._principal("teacher")
        status, body = dispatch(
            create_job_handler, VALID_JOB, principal, self.runtime.jobs
        )
        self.assertEqual(status, 201)
        self.assertEqual(body["code"], SUCCESS_CODE)
        job = body["data"]["job"]
        self.assertTrue(job["job_id"].startswith("job_"))
        self.assertEqual(job["company_name"], VALID_JOB["company_name"])
        self.assertEqual(job["creator_role"], "teacher")
        self.assertEqual(job["creator_user_id"], principal.user_id)
        self.assertNotIn("password", job)
        self.assertNotIn("token", job)

    # 2. 三类角色各一条
    def test_02_three_roles_can_each_create(self) -> None:
        for index, role in enumerate(("student", "teacher", "alumnus")):
            principal = self._principal(role)
            payload = dict(VALID_JOB, position_name=f"岗位{index}")
            status, body = dispatch(
                create_job_handler, payload, principal, self.runtime.jobs
            )
            self.assertEqual(status, 201, role)
            self.assertEqual(body["data"]["job"]["creator_role"], role)

    # 3. 非法参数 422
    def test_03_invalid_params_return_422(self) -> None:
        principal = self._principal()
        for payload in (
            dict(VALID_JOB, company_name="A"),
            dict(VALID_JOB, position_name=""),
            dict(VALID_JOB, jd_text="招人"),
            dict(VALID_JOB, internship_period="x" * 101),
            "not-a-dict",
        ):
            status, body = dispatch(
                create_job_handler, payload, principal, self.runtime.jobs
            )
            self.assertEqual(status, 422, str(payload)[:40])
            self.assertEqual(body["code"], ErrorCode.INVALID_PARAM.value)

    # 4. 重复创建 409（同批次去重）
    def test_04_duplicate_returns_409(self) -> None:
        principal = self._principal()
        status, _ = dispatch(
            create_job_handler, VALID_JOB, principal, self.runtime.jobs
        )
        self.assertEqual(status, 201)
        status, body = dispatch(
            create_job_handler, VALID_JOB, principal, self.runtime.jobs
        )
        self.assertEqual(status, 409)
        self.assertEqual(body["code"], ErrorCode.JOB_ALREADY_EXISTS.value)

        # 不同录入人、同企业同岗位允许（不冲突）
        other = self._principal()
        status, _ = dispatch(
            create_job_handler, VALID_JOB, other, self.runtime.jobs
        )
        self.assertEqual(status, 201)

    # 5. 未登录 401
    def test_05_unauthenticated_returns_401(self) -> None:
        for principal in (None, ANONYMOUS_PRINCIPAL):
            status, body = dispatch(
                create_job_handler, VALID_JOB, principal, self.runtime.jobs
            )
            self.assertEqual(status, 401)
            self.assertEqual(body["code"], ErrorCode.UNAUTHORIZED.value)
        status, body = dispatch(
            mine_jobs_handler, None, self.runtime.jobs
        )
        self.assertEqual(status, 401)

    # 附加：角色不允 403（Q6 收窄范围后）
    def test_06_role_not_allowed_returns_403(self) -> None:
        restricted = build_runtime(
            self.settings(
                job_create_allowed_roles=("student", "teacher"),
                users_file=str(self.data_dir / "r_users.json"),
                jobs_file=str(self.data_dir / "r_jobs.json"),
            )
        )
        account = "u" + secrets.token_hex(4)
        dispatch(
            register_handler,
            {
                "account": account,
                "password": "Test2024pass",
                "display_name": "测试用户",
                "role": "alumnus",
            },
            restricted.auth,
        )
        _, body = dispatch(
            login_handler,
            {"account": account, "password": "Test2024pass"},
            restricted.auth,
        )
        principal = restricted.tokens.verify(body["data"]["access_token"])
        status, body = dispatch(
            create_job_handler, VALID_JOB, principal, restricted.jobs
        )
        self.assertEqual(status, 403)
        self.assertEqual(body["code"], ErrorCode.FORBIDDEN.value)

    # 附加：仅查询本人录入
    def test_07_mine_returns_only_own_records(self) -> None:
        first = self._principal()
        second = self._principal()
        dispatch(create_job_handler, VALID_JOB, first, self.runtime.jobs)
        dispatch(
            create_job_handler,
            dict(VALID_JOB, position_name="另一个岗位"),
            first,
            self.runtime.jobs,
        )
        dispatch(create_job_handler, VALID_JOB, second, self.runtime.jobs)

        status, body = dispatch(mine_jobs_handler, first, self.runtime.jobs)
        self.assertEqual(status, 200)
        self.assertEqual(body["data"]["total"], 2)
        for item in body["data"]["items"]:
            self.assertEqual(item["creator_user_id"], first.user_id)

        status, empty = dispatch(mine_jobs_handler, second, self.runtime.jobs)
        self.assertEqual(status, 200)
        self.assertEqual(empty["data"]["total"], 1)

    # 附加：JSON 持久化后模拟进程重启
    def test_08_jobs_persist_across_restart(self) -> None:
        principal = self._principal()
        status, body = dispatch(
            create_job_handler, VALID_JOB, principal, self.runtime.jobs
        )
        self.assertEqual(status, 201)
        job_id = body["data"]["job"]["job_id"]
        self.assertTrue((self.data_dir / "jobs.json").is_file())

        restarted = build_runtime(self.runtime.settings)
        self.assertIsNotNone(restarted.jobs.get(job_id))


if __name__ == "__main__":
    unittest.main(verbosity=2)
