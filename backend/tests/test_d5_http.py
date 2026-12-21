"""D5-01：前端静态资源 + usage 导出的 HTTP 层端到端测试（真实 httpx + ASGI）。

覆盖任务四.3 / 六.3 / 七.5：
- GET / 返回 200 与 HTML；GET /static/js/api.js 返回 200；CSS 可访问
- /api/v1/* 优先于静态托管（未登录 /me 返回 401 统一信封，而非静态 404）
- usage 导出：正常 200 / 无权限 403 / 未登录 401
"""
from __future__ import annotations

import asyncio
import secrets
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx

from app.config import Settings
from app.main import create_app


class D5HttpTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        data = Path(self._tmp.name)
        settings = Settings(
            session_secret=secrets.token_hex(32),
            llm_api_key=secrets.token_hex(16),
            pbkdf2_iterations=1_000,
            users_file=str(data / "users.json"),
            jobs_file=str(data / "jobs.json"),
            profile_file=str(data / "profile.json"),
            resumes_file=str(data / "resumes.json"),
            interviews_file=str(data / "interviews.json"),
            audio_temp_dir=str(data / "audio_tmp"),
            usage_events_file=str(data / "usage_events.json"),
            allow_public_teacher_registration=True,
            # frontend_dir 使用默认值 frontend/static（真实静态目录）
        )
        self.app = create_app(settings)

    def _client(self):
        return httpx.AsyncClient(
            transport=httpx.ASGITransport(app=self.app),
            base_url="http://testserver",
        )

    @staticmethod
    async def _register(client, account, role):
        await client.post("/api/v1/auth/register", json={
            "account": account, "password": "Test2024pass",
            "display_name": account, "role": role,
        })
        login = await client.post("/api/v1/auth/login", json={
            "account": account, "password": "Test2024pass",
        })
        return {"Authorization": "Bearer " + login.json()["data"]["access_token"]}

    def test_01_static_assets_and_api_priority(self) -> None:
        async def scenario():
            async with self._client() as client:
                root = await client.get("/")
                self.assertEqual(root.status_code, 200, root.text[:200])
                self.assertIn("<!DOCTYPE html>", root.text)
                self.assertIn("AI 赋能职业发展", root.text)

                js = await client.get("/static/js/api.js")
                self.assertEqual(js.status_code, 200, js.text[:200])
                self.assertIn("CareerAPI", js.text)

                auth_js = await client.get("/static/js/auth.js")
                self.assertEqual(auth_js.status_code, 200)
                css = await client.get("/static/css/app.css")
                self.assertEqual(css.status_code, 200)
                self.assertIn("@media", css.text)

                # API 优先于静态挂载：未登录 /me 返回 401 统一信封，不是静态 404
                me = await client.get("/api/v1/auth/me")
                self.assertEqual(me.status_code, 401)
                self.assertEqual(me.json()["code"], "E_UNAUTHORIZED")
                return {"root": 200, "api.js": 200, "auth.js": 200,
                        "app.css": 200, "api_me_anon": 401}

        print("D5 static http:", asyncio.run(scenario()))

    def test_02_usage_export_http(self) -> None:
        async def scenario():
            async with self._client() as client:
                # 未登录 401
                anon = await client.get("/api/v1/usage/export")
                self.assertEqual(anon.status_code, 401, anon.text)
                self.assertEqual(anon.json()["code"], "E_UNAUTHORIZED")

                # teacher 200
                th = await self._register(client, "ut_" + secrets.token_hex(4), "teacher")
                ok = await client.get("/api/v1/usage/export", headers=th)
                self.assertEqual(ok.status_code, 200, ok.text)
                data = ok.json()["data"]
                self.assertIn("row_count", data)
                self.assertEqual(data["columns"],
                                 ["event_id", "event_type", "user_id", "timestamp", "result"])
                # D6-01：此处只发生了注册（register），无简历 / 面试事件 → 仍为 false
                self.assertFalse(data["q5_three_events_recorded"])

                # student 403
                sh = await self._register(client, "us_" + secrets.token_hex(4), "student")
                denied = await client.get("/api/v1/usage/export", headers=sh)
                self.assertEqual(denied.status_code, 403, denied.text)
                self.assertEqual(denied.json()["code"], "E_FORBIDDEN")
                return {"anon": 401, "teacher": 200, "student": 403}

        print("D5 usage http:", asyncio.run(scenario()))

    def test_03_openapi_has_19_paths(self) -> None:
        spec = self.app.openapi()
        paths = sorted(spec.get("paths", {}).keys())
        # 原 19 条 + P0/P1 新增 5 条路径 = 24
        self.assertEqual(len(paths), 24)
        self.assertIn("/api/v1/usage/export", paths)
        self.assertIn("/api/v1/recommendations/download", paths)
        print("openapi_path_count:", len(paths))


if __name__ == "__main__":
    unittest.main(verbosity=2)
