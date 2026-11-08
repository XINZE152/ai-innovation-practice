"""D3-01：二/4、二/5、二/6 的 HTTP 层端到端测试（真实 httpx + ASGI）。

覆盖三个模块各四类场景中的 HTTP 通路：
- 正常：PUT/GET profile、POST/GET/PDF resume、POST/GET/answers/audio interview
- 边界：空表、短答案追问
- 异常：参数 422、未授权音频 403、未登录 401
- 未登录：每个模块至少一个 401 断言
"""
from __future__ import annotations

import asyncio
import base64
import secrets
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx

from app.config import Settings
from app.main import create_app

RESUME = {
    "title": "张三 - AI 算法实习生",
    "summary": "熟悉 Python 与大模型应用开发，参与过课程级 RAG 项目，具备数据处理与团队协作经验。",
    "skills": ["Python", "PyTorch", "RAG", "SQL"],
    "projects": [{"title": "AI 面试系统", "description": "负责后端接口与模型接入。"}],
    "education": "中国计量大学 人工智能专业",
}


class D3ModuleHttpTests(unittest.TestCase):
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
        )
        self.app = create_app(settings)

    def _client(self):
        return httpx.AsyncClient(
            transport=httpx.ASGITransport(app=self.app),
            base_url="http://testserver",
        )

    @staticmethod
    async def _headers(client):
        account = "u" + secrets.token_hex(4)
        await client.post("/api/v1/auth/register", json={
            "account": account, "password": "Test2024pass",
            "display_name": "D3 端到端", "role": "student",
        })
        login = await client.post("/api/v1/auth/login", json={
            "account": account, "password": "Test2024pass",
        })
        return {"Authorization": "Bearer "
                + login.json()["data"]["access_token"]}

    def test_01_profile_http(self) -> None:
        async def scenario():
            async with self._client() as client:
                headers = await self._headers(client)
                put = await client.put("/api/v1/profile/skills", headers=headers,
                                       json={"skills": [
                                           {"skill_name": "Python", "level": 3},
                                           {"skill_name": "RAG", "level": 4},
                                       ]})
                self.assertEqual(put.status_code, 200, put.text)
                get = await client.get("/api/v1/profile/skills", headers=headers)
                self.assertEqual(get.json()["data"]["total"], 2)
                bad = await client.put("/api/v1/profile/skills", headers=headers,
                                       json={"skills": [{"skill_name": "A", "level": 9}]})
                self.assertEqual(bad.status_code, 422)
                empty = await client.put("/api/v1/profile/skills", headers=headers,
                                         json={"skills": []})
                self.assertEqual(empty.json()["data"]["total"], 0)
                anon = await client.get("/api/v1/profile/skills")
                self.assertEqual(anon.status_code, 401)
                return {"put": 200, "get": 200, "invalid": 422,
                        "empty": 200, "anon": 401}

        print("D3 profile http:", asyncio.run(scenario()))

    def test_02_resume_http_including_pdf(self) -> None:
        async def scenario():
            async with self._client() as client:
                headers = await self._headers(client)
                created = await client.post("/api/v1/resumes", headers=headers,
                                            json=RESUME)
                self.assertEqual(created.status_code, 201, created.text)
                rid = created.json()["data"]["resume"]["resume_id"]
                get = await client.get(f"/api/v1/resumes/{rid}", headers=headers)
                self.assertEqual(get.status_code, 200)
                html_resp = await client.get(f"/api/v1/resumes/{rid}/html",
                                             headers=headers)
                self.assertIn("size: A4", html_resp.json()["data"]["html"])
                pdf = await client.post(f"/api/v1/resumes/{rid}/pdf",
                                        headers=headers)
                self.assertEqual(pdf.status_code, 200, pdf.text)
                data = pdf.json()["data"]
                self.assertEqual(data["pdf_pages"], 1)
                self.assertTrue(base64.b64decode(
                    data["content_base64"]).startswith(b"%PDF"))
                bad = await client.post("/api/v1/resumes", headers=headers,
                                        json=dict(RESUME, title=""))
                self.assertEqual(bad.status_code, 422)
                anon = await client.post("/api/v1/resumes", json=RESUME)
                self.assertEqual(anon.status_code, 401)
                return {"create": 201, "get": 200, "html": 200,
                        "pdf": 200, "pdf_pages": data["pdf_pages"],
                        "invalid": 422, "anon": 401}

        print("D3 resume http:", asyncio.run(scenario()))

    def test_03_interview_http_including_audio(self) -> None:
        async def scenario():
            async with self._client() as client:
                headers = await self._headers(client)
                created = await client.post("/api/v1/interviews", headers=headers,
                                            json={"resume_id": None})
                self.assertEqual(created.status_code, 201, created.text)
                iid = created.json()["data"]["interview"]["interview_id"]
                q = created.json()["data"]["next_question"]["question_id"]
                ans = await client.post(f"/api/v1/interviews/{iid}/answers",
                                        headers=headers,
                                        json={"question_id": q,
                                              "answer_text": "做过项目"})
                self.assertEqual(ans.status_code, 200, ans.text)
                self.assertIsNotNone(ans.json()["data"]["followup"])

                no_consent = await client.post(
                    f"/api/v1/interviews/{iid}/audio", headers=headers,
                    files={"audio": ("a.webm", b"RIFF" + b"\x00" * 64,
                                     "audio/webm")},
                    data={"consent": "false"},
                )
                self.assertEqual(no_consent.status_code, 403)
                audio = await client.post(
                    f"/api/v1/interviews/{iid}/audio", headers=headers,
                    files={"audio": ("a.webm", b"RIFF" + b"\x00" * 64,
                                     "audio/webm")},
                    data={"consent": "true"},
                )
                self.assertEqual(audio.status_code, 200, audio.text)
                self.assertTrue(audio.json()["data"]["temp_file_purged"])
                get = await client.get(f"/api/v1/interviews/{iid}",
                                       headers=headers)
                self.assertEqual(get.status_code, 200)
                bad = await client.post(f"/api/v1/interviews/{iid}/answers",
                                        headers=headers,
                                        json={"question_id": q,
                                              "answer_text": "x"})
                self.assertEqual(bad.status_code, 422)
                anon = await client.post("/api/v1/interviews",
                                         json={"resume_id": None})
                self.assertEqual(anon.status_code, 401)
                return {"create": 201, "answer": 200, "audio_denied": 403,
                        "audio": 200, "get": 200, "invalid": 422, "anon": 401}

        print("D3 interview http:", asyncio.run(scenario()))


if __name__ == "__main__":
    unittest.main(verbosity=2)
