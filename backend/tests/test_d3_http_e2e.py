"""D3-01：D1/D2 六个接口的 HTTP 层端到端补跑（真实 httpx + ASGI）。

依赖就绪（阿里镜像安装成功）后执行：
- R-01：POST /api/v1/auth/register、POST /api/v1/auth/login、GET /api/v1/auth/me
- R-02：POST /api/v1/jobs、GET /api/v1/jobs/mine
- R-03：POST /api/v1/skills/analyze
- create_app().openapi() 生成
- 未登录访问 /me 返回 401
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

JD_TEXT = (
    "负责大模型应用开发，要求熟悉 Python、PyTorch 与 Transformer，"
    "了解 RAG 检索增强生成，具备 SQL 数据处理与团队协作能力，"
    "参与算法设计与服务部署，并撰写相关技术文档。"
)


class HttpE2ETests(unittest.TestCase):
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
            # D4：留痕事件文件指向临时目录，不污染 .data/
            usage_events_file=str(data / "usage_events.json"),
            allow_public_teacher_registration=True,
        )
        self.app = create_app(settings)

    def _client(self):
        return httpx.AsyncClient(
            transport=httpx.ASGITransport(app=self.app),
            base_url="http://testserver",
        )

    def test_01_r01_three_endpoints(self) -> None:
        async def scenario():
            async with self._client() as client:
                reg = await client.post(
                    "/api/v1/auth/register",
                    json={
                        "account": "e2e_user01",
                        "password": "E2e2024pass",
                        "display_name": "端到端测试",
                        "role": "student",
                    },
                )
                self.assertEqual(reg.status_code, 201, reg.text)
                self.assertEqual(reg.json()["code"], "OK")

                login = await client.post(
                    "/api/v1/auth/login",
                    json={"account": "e2e_user01", "password": "E2e2024pass"},
                )
                self.assertEqual(login.status_code, 200, login.text)
                token = login.json()["data"]["access_token"]

                me = await client.get(
                    "/api/v1/auth/me",
                    headers={"Authorization": "Bearer " + token},
                )
                self.assertEqual(me.status_code, 200, me.text)
                self.assertEqual(me.json()["data"]["user"]["account"], "e2e_user01")
                return {"register": 201, "login": 200, "me": 200}

        result = asyncio.run(scenario())
        print("R-01 e2e:", result)

    def test_02_unauthenticated_me_returns_401(self) -> None:
        async def scenario():
            async with self._client() as client:
                resp = await client.get("/api/v1/auth/me")
                self.assertEqual(resp.status_code, 401, resp.text)
                self.assertEqual(resp.json()["code"], "E_UNAUTHORIZED")
                return resp.status_code

        print("unauthenticated /me:", asyncio.run(scenario()))

    def test_03_r02_two_endpoints(self) -> None:
        async def scenario():
            async with self._client() as client:
                await client.post(
                    "/api/v1/auth/register",
                    json={
                        "account": "e2e_teacher",
                        "password": "E2e2024pass",
                        "display_name": "端到端教师",
                        "role": "teacher",
                    },
                )
                login = await client.post(
                    "/api/v1/auth/login",
                    json={"account": "e2e_teacher", "password": "E2e2024pass"},
                )
                headers = {
                    "Authorization": "Bearer "
                    + login.json()["data"]["access_token"]
                }
                created = await client.post(
                    "/api/v1/jobs",
                    headers=headers,
                    json={
                        "company_name": "端到端科技有限公司",
                        "position_name": "AI 算法实习生",
                        "jd_text": JD_TEXT,
                    },
                )
                self.assertEqual(created.status_code, 201, created.text)
                mine = await client.get("/api/v1/jobs/mine", headers=headers)
                self.assertEqual(mine.status_code, 200, mine.text)
                self.assertEqual(mine.json()["data"]["total"], 1)
                return {"create": 201, "mine": 200}

        result = asyncio.run(scenario())
        print("R-02 e2e:", result)

    def test_04_r03_analyze_endpoint(self) -> None:
        async def scenario():
            async with self._client() as client:
                await client.post(
                    "/api/v1/auth/register",
                    json={
                        "account": "e2e_skills",
                        "password": "E2e2024pass",
                        "display_name": "端到端分析",
                        "role": "student",
                    },
                )
                login = await client.post(
                    "/api/v1/auth/login",
                    json={"account": "e2e_skills", "password": "E2e2024pass"},
                )
                headers = {
                    "Authorization": "Bearer "
                    + login.json()["data"]["access_token"]
                }
                resp = await client.post(
                    "/api/v1/skills/analyze",
                    headers=headers,
                    json={"jd_text": JD_TEXT},
                )
                self.assertEqual(resp.status_code, 200, resp.text)
                self.assertGreaterEqual(resp.json()["data"]["count"], 3)
                return resp.status_code

        print("R-03 e2e:", asyncio.run(scenario()))

    def test_05_openapi_generation(self) -> None:
        spec = self.app.openapi()
        paths = sorted(spec.get("paths", {}).keys())
        # 原 19 条 + P0/P1 新增 5 条路径（change-password / reset-password / batch-import / resumes/mine / interviews/mine）= 24
        self.assertEqual(len(paths), 24)
        self.assertIn("/api/v1/auth/me", paths)
        self.assertIn("/api/v1/interviews/{interview_id}/audio", paths)
        for path in (
            "/api/v1/recommendations/query",
            "/api/v1/recommendations/custom-resume",
            "/api/v1/recommendations/download",
            "/api/v1/usage/export",
        ):
            self.assertIn(path, paths)
        print("openapi_path_count:", len(paths))


if __name__ == "__main__":
    unittest.main(verbosity=2)
