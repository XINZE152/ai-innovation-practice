"""R-01 注册登录最小测试（标准库 unittest，无需第三方依赖）。

四类必测场景（对应 docs/测试与证据登记.md）：
1. 正常注册 → 登录 → 获取当前用户
2. 重复注册
3. 密码错误
4. 未登录访问受保护接口
附加：fail-closed 配置、日志脱敏、口令不明文、Q6 范围配置、契约一致性。
D2 修改：数据文件指向临时目录；追加 test_10（JSON 持久化后模拟进程重启）。
"""
from __future__ import annotations

import secrets
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.api.auth import dispatch, login_handler, me_handler, register_handler
from app.config import ConfigurationError, load_settings
from app.core.errors import ErrorCode, SUCCESS_CODE
from app.core.security import Permission, require
from app.services.auth_service import AuthService
from tests.helpers import TempDataMixin

ROOT = Path(__file__).resolve().parents[2]
VALID_USER = {
    "account": "20240101",
    "password": "Stu2024pass",
    "display_name": "张三",
    "role": "student",
    "email": "zs@example.edu",
}


class R01AuthTests(TempDataMixin, unittest.TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.settings_value = self.settings()
        self.service = AuthService(self.settings_value)

    # 1. 正常注册登录
    def test_01_register_login_and_me(self) -> None:
        status, body = dispatch(register_handler, VALID_USER, self.service)
        self.assertEqual(status, 201)
        self.assertEqual(body["code"], SUCCESS_CODE)
        self.assertEqual(body["message"], "success")
        self.assertTrue(body["trace_id"])
        user = body["data"]["user"]
        self.assertEqual(user["account"], "20240101")
        self.assertEqual(user["role"], "student")
        for forbidden in ("password", "password_hash", "salt", "secret"):
            self.assertNotIn(forbidden, user)

        status, body = dispatch(
            login_handler,
            {"account": "20240101", "password": "Stu2024pass"},
            self.service,
        )
        self.assertEqual(status, 200)
        self.assertEqual(body["code"], SUCCESS_CODE)
        self.assertEqual(body["data"]["token_type"], "bearer")
        self.assertEqual(body["data"]["expires_in"], 28800)
        token = body["data"]["access_token"]
        self.assertEqual(token.count("."), 1)

        dependency = require(Permission.USER_READ_SELF, self.service.tokens)
        principal = dependency("Bearer " + token)
        status, body = dispatch(me_handler, principal, self.service)
        self.assertEqual(status, 200)
        self.assertEqual(body["data"]["user"]["user_id"], user["user_id"])
        self.assertEqual(body["data"]["role"], "student")

    # 2. 重复注册
    def test_02_duplicate_register_returns_409(self) -> None:
        dispatch(register_handler, VALID_USER, self.service)
        status, body = dispatch(register_handler, VALID_USER, self.service)
        self.assertEqual(status, 409)
        self.assertEqual(body["code"], ErrorCode.USER_ALREADY_EXISTS.value)
        self.assertEqual(body["data"], {})
        self.assertTrue(body["trace_id"])
        status, body = dispatch(
            register_handler, dict(VALID_USER, account="20240101"), self.service
        )
        self.assertEqual(status, 409)

    # 3. 密码错误
    def test_03_wrong_password_returns_401(self) -> None:
        dispatch(register_handler, VALID_USER, self.service)
        status, body = dispatch(
            login_handler,
            {"account": "20240101", "password": "WrongPass999"},
            self.service,
        )
        self.assertEqual(status, 401)
        self.assertEqual(body["code"], ErrorCode.INVALID_CREDENTIALS.value)
        self.assertEqual(body["message"], "账号或密码错误")
        status2, body2 = dispatch(
            login_handler,
            {"account": "nosuchuser", "password": "WrongPass999"},
            self.service,
        )
        self.assertEqual(status2, 401)
        self.assertEqual(body2["code"], body["code"])
        self.assertEqual(body2["message"], body["message"])

    # 4. 未登录访问受保护接口
    def test_04_unauthenticated_me_returns_401(self) -> None:
        dependency = require(Permission.USER_READ_SELF, self.service.tokens)

        def protected_call(authorization):
            return me_handler(dependency(authorization), self.service)

        status, body = dispatch(protected_call, None)
        self.assertEqual(status, 401)
        self.assertEqual(body["code"], ErrorCode.UNAUTHORIZED.value)
        self.assertEqual(body["message"], "缺少访问令牌")

        status, body = dispatch(protected_call, "Token abc")
        self.assertEqual(status, 401)
        self.assertEqual(body["message"], "令牌格式不正确")

        status, body = dispatch(protected_call, "Bearer forged.token")
        self.assertEqual(status, 401)
        self.assertEqual(body["code"], ErrorCode.TOKEN_INVALID.value)

    # 附加：输入校验（3.1）
    def test_05_invalid_params_return_422(self) -> None:
        status, body = dispatch(
            register_handler, dict(VALID_USER, account="a b"), self.service
        )
        self.assertEqual(status, 422)
        self.assertEqual(body["code"], ErrorCode.INVALID_PARAM.value)
        # 以下 password 为测试用「无字母」非法样例，不是任何真实凭证
        status, body = dispatch(
            register_handler, dict(VALID_USER, password="12345678"), self.service
        )
        self.assertEqual(status, 422)
        status, body = dispatch(
            register_handler, dict(VALID_USER, role="admin"), self.service
        )
        self.assertEqual(status, 422)

    # 附加：fail-closed 配置
    def test_06_fail_closed_on_missing_or_placeholder_secret(self) -> None:
        with self.assertRaises(ConfigurationError):
            load_settings(env={})
        with self.assertRaises(ConfigurationError):
            load_settings(
                env={
                    "SESSION_SECRET": "YOUR_SESSION_SECRET",
                    "LLM_API_KEY": "x",
                }
            )
        with self.assertRaises(ConfigurationError):
            load_settings(
                env={"SESSION_SECRET": "x", "LLM_API_KEY": "YOUR_LLM_API_KEY"}
            )
        settings = load_settings(
            env={
                "SESSION_SECRET": secrets.token_hex(16),
                "LLM_API_KEY": secrets.token_hex(16),
                "MYSQL_USER": "root",
                "MYSQL_PASSWORD": "test_password",
                "MYSQL_DATABASE": "ai_career_test",
            }
        )
        self.assertEqual(settings.token_ttl_seconds, 28800)
        self.assertEqual(settings.registration_allowed_roles, ())
        self.assertEqual(settings.llm_provider, "mock")
        self.assertEqual(settings.mysql_database, "ai_career_test")

    # 附加：日志与存储不泄露敏感信息（3.2）
    def test_07_no_plaintext_password_or_token_in_logs_or_store(self) -> None:
        with self.assertLogs("app.auth", level="INFO") as captured:
            dispatch(register_handler, VALID_USER, self.service)
            _, login_body = dispatch(
                login_handler,
                {"account": "20240101", "password": "Stu2024pass"},
                self.service,
            )
        logs = "\n".join(captured.output)
        self.assertNotIn(VALID_USER["password"], logs)
        self.assertNotIn(login_body["data"]["access_token"], logs)
        self.assertNotIn(self.service.tokens._secret.decode("utf-8"), logs)
        record = self.service._store.get_by_account("20240101")
        self.assertNotEqual(record.password_hash, VALID_USER["password"])
        self.assertTrue(record.password_hash.startswith("pbkdf2_sha256$"))

    # 附加：Q6 范围作为配置项，默认为空（通用注册，不写死仅限师生）
    def test_08_registration_scope_is_configurable(self) -> None:
        unrestricted = AuthService(
            self.settings(
                users_file=str(self.data_dir / "unrestricted_users.json"),
                jobs_file=str(self.data_dir / "unrestricted_jobs.json"),
            )
        )
        status, _ = dispatch(
            register_handler, dict(VALID_USER, role="teacher"), unrestricted
        )
        self.assertEqual(status, 201)

        restricted = AuthService(
            self.settings(
                registration_allowed_roles=("student",),
                users_file=str(self.data_dir / "restricted_users.json"),
                jobs_file=str(self.data_dir / "restricted_jobs.json"),
            )
        )
        status, body = dispatch(
            register_handler, dict(VALID_USER, role="teacher"), restricted
        )
        self.assertEqual(status, 403)
        self.assertEqual(body["code"], ErrorCode.FORBIDDEN.value)

    # 附加：契约与实现路径一致
    def test_09_contract_documents_all_three_endpoints(self) -> None:
        contract = (ROOT / "docs" / "api" / "auth.md").read_text(encoding="utf-8")
        for path in (
            "POST /api/v1/auth/register",
            "POST /api/v1/auth/login",
            "GET /api/v1/auth/me",
        ):
            self.assertIn(path, contract)
        self.assertIn("T-02", contract)
        self.assertIn("REGISTRATION_ALLOWED_ROLES", contract)

    # D2 追加：JSON 持久化后模拟进程重启仍能读回账号
    def test_10_json_persistence_survives_restart(self) -> None:
        status, body = dispatch(register_handler, VALID_USER, self.service)
        self.assertEqual(status, 201)
        account = body["data"]["user"]["account"]

        restarted = AuthService(self.settings_value)  # 同一配置 = 同一密钥
        record = restarted._store.get_by_account(account)
        self.assertIsNotNone(record)
        self.assertEqual(record.display_name, VALID_USER["display_name"])
        status, body = dispatch(
            login_handler,
            {"account": account, "password": VALID_USER["password"]},
            restarted,
        )
        self.assertEqual(status, 200)
        self.assertEqual(body["code"], SUCCESS_CODE)

    # FEAT-AUTH-01：可选 grade 字段校验、持久化与旧记录向后兼容解码
    def test_11_optional_grade_field_and_legacy_decode(self) -> None:
        status, body = dispatch(
            register_handler,
            dict(VALID_USER, account="grade_stu_01", grade="大二"),
            self.service,
        )
        self.assertEqual(status, 201)
        self.assertEqual(body["data"]["user"]["grade"], "大二")

        status_bad, body_bad = dispatch(
            register_handler,
            dict(VALID_USER, account="grade_stu_bad", grade="大五"),
            self.service,
        )
        self.assertEqual(status_bad, 422)
        self.assertEqual(body_bad["code"], ErrorCode.INVALID_PARAM.value)

        status_none, body_none = dispatch(
            register_handler,
            dict(VALID_USER, account="grade_stu_none"),
            self.service,
        )
        self.assertEqual(status_none, 201)
        self.assertIsNone(body_none["data"]["user"]["grade"])

        # 模拟旧版 JSON 记录（无 grade 键）
        from app.services.auth_service import MySQLUserStore

        legacy = MySQLUserStore._decode(
            {
                "user_id": "usr_legacy",
                "account": "legacy01",
                "display_name": "旧账号",
                "role": "student",
                "email": None,
                "password_hash": "pbkdf2_sha256$1000$aa$bb",
                "created_at": 1700000000,
            }
        )
        self.assertIsNone(legacy.grade)


if __name__ == "__main__":
    unittest.main(verbosity=2)
