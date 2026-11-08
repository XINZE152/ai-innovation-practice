"""二/4 技能自评测试（D3-01）：正常、边界、异常、未登录四类。"""
from __future__ import annotations

import secrets
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.api.auth import dispatch, login_handler, register_handler
from app.api.profile import get_profile_handler, put_profile_handler
from app.core.errors import ErrorCode
from app.services.runtime import build_runtime
from tests.helpers import TempDataMixin


class D3ProfileTests(TempDataMixin, unittest.TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.runtime = build_runtime(self.settings())

    def _principal(self):
        account = "u" + secrets.token_hex(4)
        dispatch(
            register_handler,
            {"account": account, "password": "Test2024pass",
             "display_name": "自评测试", "role": "student"},
            self.runtime.auth,
        )
        _, body = dispatch(
            login_handler,
            {"account": account, "password": "Test2024pass"},
            self.runtime.auth,
        )
        return self.runtime.tokens.verify(body["data"]["access_token"])

    # 正常
    def test_01_put_and_get(self) -> None:
        principal = self._principal()
        payload = {
            "skills": [
                {"skill_name": "Python", "level": 3,
                 "source": "self_assessment", "note": "课程项目"},
                {"skill_name": "PyTorch", "level": 2},
            ]
        }
        status, body = dispatch(
            put_profile_handler, payload, principal, self.runtime.profile
        )
        self.assertEqual(status, 200)
        self.assertEqual(body["data"]["total"], 2)
        self.assertEqual(body["data"]["skills"][0]["level"], 3)

        status, body = dispatch(
            get_profile_handler, principal, self.runtime.profile
        )
        self.assertEqual(status, 200)
        self.assertEqual(body["data"]["total"], 2)
        self.assertEqual(body["data"]["skills"][0]["skill_name"], "Python")

    # 边界：0 与 4 级、空表、整表覆盖
    def test_02_boundary_levels_and_empty_and_replace(self) -> None:
        principal = self._principal()
        payload = {"skills": [
            {"skill_name": "A", "level": 0},
            {"skill_name": "B", "level": 4},
        ]}
        status, body = dispatch(
            put_profile_handler, payload, principal, self.runtime.profile
        )
        self.assertEqual(status, 200)
        self.assertEqual([item["level"] for item in body["data"]["skills"]], [0, 4])

        status, body = dispatch(
            put_profile_handler, {"skills": []}, principal, self.runtime.profile
        )
        self.assertEqual(status, 200)
        self.assertEqual(body["data"]["skills"], [])
        self.assertEqual(body["data"]["total"], 0)

    # 异常：越界 / 非法来源 / 重复 / 超量
    def test_03_invalid_params(self) -> None:
        principal = self._principal()
        cases = [
            ({"skills": [{"skill_name": "Python", "level": 5}]}, 422,
             ErrorCode.INVALID_PARAM),
            ({"skills": [{"skill_name": "Python", "level": True}]}, 422,
             ErrorCode.INVALID_PARAM),
            ({"skills": [{"skill_name": "", "level": 2}]}, 422,
             ErrorCode.INVALID_PARAM),
            ({"skills": [{"skill_name": "A", "level": 1},
                         {"skill_name": "a", "level": 2}]}, 422,
             ErrorCode.INVALID_PARAM),
            ({"skills": [{"skill_name": "A", "level": 2,
                          "source": "exam"}]}, 403, ErrorCode.FORBIDDEN),
            ({"skills": [{"skill_name": "A", "level": 2,
                          "source": "unknown"}]}, 422,
             ErrorCode.INVALID_PARAM),
            ({"skills": [{"skill_name": f"S{i}", "level": 1}
                         for i in range(51)]}, 422, ErrorCode.INVALID_PARAM),
            ({"skills": "not-list"}, 422, ErrorCode.INVALID_PARAM),
        ]
        for payload, expected_status, expected_code in cases:
            status, body = dispatch(
                put_profile_handler, payload, principal, self.runtime.profile
            )
            self.assertEqual(status, expected_status, str(payload)[:60])
            self.assertEqual(body["code"], expected_code.value)

    # 未登录
    def test_04_unauthenticated(self) -> None:
        for handler, args in (
            (put_profile_handler, ({"skills": []}, None, self.runtime.profile)),
            (get_profile_handler, (None, self.runtime.profile)),
        ):
            status, body = dispatch(handler, *args)
            self.assertEqual(status, 401)
            self.assertEqual(body["code"], ErrorCode.UNAUTHORIZED.value)

    # 归属隔离
    def test_05_profiles_are_isolated(self) -> None:
        first, second = self._principal(), self._principal()
        dispatch(
            put_profile_handler,
            {"skills": [{"skill_name": "Python", "level": 3}]},
            first, self.runtime.profile,
        )
        _, body = dispatch(get_profile_handler, second, self.runtime.profile)
        self.assertEqual(body["data"]["total"], 0)

    # 持久化重启
    def test_06_persists_across_restart(self) -> None:
        principal = self._principal()
        dispatch(
            put_profile_handler,
            {"skills": [{"skill_name": "RAG", "level": 4}]},
            principal, self.runtime.profile,
        )
        restarted = build_runtime(self.runtime.settings)
        _, body = dispatch(get_profile_handler, principal, restarted.profile)
        self.assertEqual(body["data"]["total"], 1)
        self.assertEqual(body["data"]["skills"][0]["skill_name"], "RAG")


if __name__ == "__main__":
    unittest.main(verbosity=2)
