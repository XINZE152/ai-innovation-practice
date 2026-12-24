"""全链路日志体系专项测试（LOGGING-01）。

覆盖：
1. 双文件 JSONL 落盘（app.log 全量 + error.log 仅 WARNING/ERROR）与脱敏过滤；
2. HTTP 访问日志中间件、trace_id 贯穿（响应头 / 响应体 / 日志一致）、静态资源降噪；
3. 全局未捕获 500 异常兜底（统一信封 E_INTERNAL_ERROR + error.log 堆栈）；
4. MySQL 慢查询（阈值 0ms）与 SQL 异常日志（不泄露参数值）；
5. POST /api/v1/logs/client 匿名上报、带 Token 关联 user_id、CRLF 防注入、422 校验、IP 限流 429。
"""
from __future__ import annotations

import asyncio
import json
import logging
from pathlib import Path
import secrets
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.logging_config import configure_logging, shutdown_logging
from app.main import create_app
from app.services.db import MySQLDatabase, StorageError
from tests.helpers import TempDataMixin

try:
    import httpx

    _HAS_HTTPX = True
except ImportError:
    _HAS_HTTPX = False


def _read_jsonl(path: Path) -> list[dict]:
    if not path.is_file():
        return []
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line:
            rows.append(json.loads(line))
    return rows


@unittest.skipUnless(_HAS_HTTPX, "httpx 未安装，跳过 HTTP 日志测试")
class LoggingSystemTests(TempDataMixin, unittest.TestCase):
    def tearDown(self) -> None:
        shutdown_logging()
        super().tearDown()

    def _client(self, app):
        return httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://testserver",
        )

    def test_01_dual_file_jsonl_and_sanitization(self) -> None:
        log_dir = self.data_dir / "logs"
        settings = self.settings(
            log_to_file=True,
            log_dir=str(log_dir),
            log_level="INFO",
        )
        configure_logging(settings)
        test_logger = logging.getLogger("app.test_sanitize")
        test_logger.info(
            "login attempt Bearer super_secret_tok password=MySecret123",
            extra={"fields": {"token": "raw_jwt", "safe": "ok\r\ninjected"}},
        )
        test_logger.warning("warn_event secret=TopSecret999")
        test_logger.error("err_event api_key=sk-123456")
        shutdown_logging()

        app_rows = _read_jsonl(log_dir / "app.log")
        err_rows = _read_jsonl(log_dir / "error.log")

        self.assertEqual(len(app_rows), 3)
        self.assertEqual(len(err_rows), 2)
        for row in app_rows:
            self.assertIn("timestamp", row)
            self.assertIn("trace_id", row)
            self.assertIn("user_id", row)
            self.assertNotIn("super_secret_tok", row["message"])
            self.assertNotIn("MySecret123", row["message"])
            self.assertNotIn("TopSecret999", row["message"])
            self.assertNotIn("sk-123456", row["message"])
        self.assertEqual(app_rows[0]["fields"]["token"], "***")
        self.assertNotIn("\n", app_rows[0]["fields"]["safe"])
        self.assertNotIn("\r", app_rows[0]["fields"]["safe"])

    def test_02_http_middleware_trace_id_and_static_noise_filter(self) -> None:
        log_dir = self.data_dir / "logs"
        settings = self.settings(
            log_to_file=True,
            log_dir=str(log_dir),
            log_level="INFO",
        )
        app = create_app(settings)

        async def scenario():
            async with self._client(app) as client:
                # 1. 合法 X-Trace-Id 透传
                custom_trace = "trace_e2e_12345678"
                acct = "log_" + secrets.token_hex(4)
                reg = await client.post(
                    "/api/v1/auth/register",
                    headers={"X-Trace-Id": custom_trace},
                    json={
                        "account": acct,
                        "password": "LogTest2026pass",
                        "display_name": "日志测试员",
                        "role": "student",
                    },
                )
                self.assertEqual(reg.status_code, 201, reg.text)
                self.assertEqual(reg.headers.get("x-trace-id"), custom_trace)
                self.assertEqual(reg.json()["trace_id"], custom_trace)

                # 2. 非法 X-Trace-Id 自动重生成（防注入）
                bad = await client.get(
                    "/api/v1/auth/me",
                    headers={"X-Trace-Id": "bad trace!@#"},
                )
                self.assertEqual(bad.status_code, 401)
                self.assertNotEqual(bad.headers.get("x-trace-id"), "bad trace!@#")
                self.assertEqual(bad.headers.get("x-trace-id"), bad.json()["trace_id"])

                # 3. 静态资源 200 降噪（不写入 INFO），404 写入 WARNING
                ok_static = await client.get("/static/favicon.svg")
                self.assertEqual(ok_static.status_code, 200)
                miss_static = await client.get("/static/not-exists-logging-test.js")
                self.assertEqual(miss_static.status_code, 404)

        asyncio.run(scenario())
        shutdown_logging()

        app_rows = _read_jsonl(log_dir / "app.log")
        traced = [r for r in app_rows if r.get("trace_id") == "trace_e2e_12345678"]
        # 同一次注册请求至少包含业务日志(app.auth)与访问日志(app.http)
        loggers = {r["logger"] for r in traced}
        self.assertIn("app.http", loggers)
        self.assertIn("app.auth", loggers)

        # /static/favicon.svg (200) 不应出现在 INFO 级别的 app.log 中
        static_ok_rows = [
            r
            for r in app_rows
            if r.get("logger") == "app.http"
            and r.get("fields", {}).get("path") == "/static/favicon.svg"
        ]
        self.assertEqual(static_ok_rows, [])

        # /static/not-exists-logging-test.js (404) 应出现在 error.log (WARNING)
        err_rows = _read_jsonl(log_dir / "error.log")
        static_404 = [
            r
            for r in err_rows
            if r.get("fields", {}).get("path") == "/static/not-exists-logging-test.js"
        ]
        self.assertTrue(static_404)
        self.assertEqual(static_404[0]["level"], "WARNING")

    def test_03_unhandled_500_envelope_and_error_log(self) -> None:
        log_dir = self.data_dir / "logs"
        settings = self.settings(
            log_to_file=True,
            log_dir=str(log_dir),
            log_level="INFO",
        )
        app = create_app(settings)

        @app.get("/api/v1/_test_boom", include_in_schema=False)
        def boom():
            raise RuntimeError("boom_internal_detail")

        # 放到根静态资源挂载之前，避免被 StaticFiles 吞掉返回 404
        app.router.routes.insert(0, app.router.routes.pop())

        async def scenario():
            async with self._client(app) as client:
                resp = await client.get("/api/v1/_test_boom")
                self.assertEqual(resp.status_code, 500)
                body = resp.json()
                self.assertEqual(body["code"], "E_INTERNAL_ERROR")
                self.assertNotIn("boom_internal_detail", body["message"])
                self.assertEqual(body["trace_id"], resp.headers.get("x-trace-id"))
                return body["trace_id"]

        trace_id = asyncio.run(scenario())
        shutdown_logging()

        err_rows = _read_jsonl(log_dir / "error.log")
        boom_rows = [r for r in err_rows if r.get("trace_id") == trace_id]
        self.assertTrue(boom_rows)
        self.assertEqual(boom_rows[0]["level"], "ERROR")
        self.assertIn("boom_internal_detail", boom_rows[0].get("exception", ""))

    def test_04_mysql_slow_query_and_sql_error_logging(self) -> None:
        log_dir = self.data_dir / "logs"
        settings = self.settings(
            log_to_file=True,
            log_dir=str(log_dir),
            log_level="INFO",
            log_slow_query_ms=0,
        )
        configure_logging(settings)
        db = MySQLDatabase(settings, verify_schema=False)

        with db.cursor() as cur:
            cur.execute("SELECT %s AS v", ("secret_param_never_log",))
            row = cur.fetchone()
            self.assertEqual(row["v"], "secret_param_never_log")

        with self.assertRaises(StorageError):
            with db.cursor() as cur:
                cur.execute(
                    "SELECT * FROM non_existent_table_xyz WHERE k = %s",
                    ("another_secret_param",),
                )

        shutdown_logging()
        err_rows = _read_jsonl(log_dir / "error.log")
        slow_rows = [r for r in err_rows if r.get("message") == "db.slow_query"]
        sql_err_rows = [r for r in err_rows if r.get("message") == "db.query_error"]

        self.assertTrue(slow_rows)
        self.assertTrue(sql_err_rows)
        raw_text = (log_dir / "error.log").read_text(encoding="utf-8")
        self.assertNotIn("secret_param_never_log", raw_text)
        self.assertNotIn("another_secret_param", raw_text)

    def test_05_client_log_endpoint_auth_sanitize_and_rate_limit(self) -> None:
        log_dir = self.data_dir / "logs"
        settings = self.settings(
            log_to_file=True,
            log_dir=str(log_dir),
            log_level="INFO",
            client_log_rate_limit=3,
        )
        app = create_app(settings)

        async def scenario():
            async with self._client(app) as client:
                # 1. 匿名上报成功 + 剥离 query + 脱敏 Bearer
                r1 = await client.post(
                    "/api/v1/logs/client",
                    json={
                        "level": "error",
                        "event": "js_error",
                        "message": "TypeError\r\nBearer leaked_tok",
                        "page": "/login.html?token=secret123",
                        "source": "/static/js/api.js",
                        "line": 42,
                        "col": 9,
                    },
                )
                self.assertEqual(r1.status_code, 200, r1.text)
                self.assertEqual(r1.json()["code"], "OK")
                self.assertTrue(r1.json()["data"]["accepted"])

                # 2. 注册登录并携带 Bearer Token 上报，关联 user_id
                acct = "cli_" + secrets.token_hex(4)
                reg = await client.post(
                    "/api/v1/auth/register",
                    json={
                        "account": acct,
                        "password": "CliTest2026pass",
                        "display_name": "前端上报测试",
                        "role": "student",
                    },
                )
                self.assertEqual(reg.status_code, 201)
                user_id = reg.json()["data"]["user"]["user_id"]
                login = await client.post(
                    "/api/v1/auth/login",
                    json={"account": acct, "password": "CliTest2026pass"},
                )
                token = login.json()["data"]["access_token"]

                r2 = await client.post(
                    "/api/v1/logs/client",
                    headers={"Authorization": f"Bearer {token}"},
                    json={
                        "level": "warn",
                        "event": "api_timeout",
                        "message": "E_TIMEOUT",
                        "page": "/resume.html",
                    },
                )
                self.assertEqual(r2.status_code, 200, r2.text)

                # 3. 非法 level 返回 422 E_INVALID_PARAM（计入限流第 3 次）
                r3 = await client.post(
                    "/api/v1/logs/client",
                    json={
                        "level": "fatal",
                        "event": "js_error",
                        "message": "bad level",
                        "page": "/index.html",
                    },
                )
                self.assertEqual(r3.status_code, 422)
                self.assertEqual(r3.json()["code"], "E_INVALID_PARAM")

                # 4. 第 4 次触发 IP 限流 429 E_RATE_LIMITED
                r4 = await client.post(
                    "/api/v1/logs/client",
                    json={
                        "level": "error",
                        "event": "js_error",
                        "message": "should rate limit",
                        "page": "/index.html",
                    },
                )
                self.assertEqual(r4.status_code, 429)
                self.assertEqual(r4.json()["code"], "E_RATE_LIMITED")
                return user_id

        uid = asyncio.run(scenario())
        shutdown_logging()

        err_rows = _read_jsonl(log_dir / "error.log")
        client_rows = [r for r in err_rows if r.get("logger") == "app.client"]
        self.assertEqual(len(client_rows), 2)
        self.assertEqual(client_rows[0]["fields"]["page"], "/login.html")
        self.assertNotIn("secret123", json.dumps(client_rows[0], ensure_ascii=False))
        self.assertNotIn("leaked_tok", json.dumps(client_rows[0], ensure_ascii=False))
        self.assertEqual(client_rows[1]["user_id"], uid)
        self.assertEqual(client_rows[1]["user_role"], "student")
        # 校验同步线程设置的用户上下文也回传到了 app.http 访问日志
        app_rows = _read_jsonl(log_dir / "app.log")
        http_authed = [
            r
            for r in app_rows
            if r.get("logger") == "app.http"
            and r.get("trace_id") == client_rows[1]["trace_id"]
        ]
        self.assertTrue(http_authed)
        self.assertEqual(http_authed[0]["user_id"], uid)
        self.assertEqual(http_authed[0]["user_role"], "student")


if __name__ == "__main__":
    unittest.main(verbosity=2)
