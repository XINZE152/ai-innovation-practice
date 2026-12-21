"""D4-01：二/7 三个接口的 HTTP 层端到端测试（真实 httpx + ASGI）。

覆盖：推荐查询 / 定制简历 / 批量下载正常通路；403（student 角色）；
401（未登录）；422（超 50 人）；zip 下载字节校验；usage_event 留痕。
"""
from __future__ import annotations

import asyncio
import base64
import io
import secrets
import sys
import tempfile
import unittest
import zipfile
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


class D4RecommendationHttpTests(unittest.TestCase):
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
        )
        self.app = create_app(settings)

    def _client(self):
        return httpx.AsyncClient(
            transport=httpx.ASGITransport(app=self.app),
            base_url="http://testserver",
        )

    @staticmethod
    async def _register(client, role: str):
        account = "u" + secrets.token_hex(5)
        await client.post("/api/v1/auth/register", json={
            "account": account, "password": "Test2024pass",
            "display_name": f"{role}-端到端", "role": role,
        })
        login = await client.post("/api/v1/auth/login", json={
            "account": account, "password": "Test2024pass",
        })
        token = login.json()["data"]["access_token"]
        return {"Authorization": "Bearer " + token}, login.json()["data"]["user"]["user_id"]

    async def _fixture(self, client):
        """建 teacher + 2 个 student（一个已授权、一个未授权）+ 1 个岗位。"""
        teacher_h, _ = await self._register(client, "teacher")
        job = await client.post("/api/v1/jobs", headers=teacher_h, json={
            "company_name": "端到端科技有限公司",
            "position_name": "AI 算法实习生",
            "jd_text": JD_TEXT,
            "internship_period": "2027-03-01 至 2027-06-30",
        })
        self.assertEqual(job.status_code, 201, job.text)
        job_id = job.json()["data"]["job"]["job_id"]

        ok_h, ok_id = await self._register(client, "student")
        put = await client.put("/api/v1/profile/skills", headers=ok_h, json={
            "skills": [{"skill_name": "Python", "level": 4},
                       {"skill_name": "SQL", "level": 3}],
            "export_authorized": True,
            "available_period": "2027-04-01 至 2027-07-31",
        })
        self.assertEqual(put.status_code, 200, put.text)

        denied_h, denied_id = await self._register(client, "student")
        await client.put("/api/v1/profile/skills", headers=denied_h, json={
            "skills": [{"skill_name": "Git", "level": 1}],
            # 不带 export_authorized → 默认 false
        })
        return teacher_h, job_id, ok_id, denied_id, denied_h

    def test_01_query_and_custom_resume_http(self) -> None:
        async def scenario():
            async with self._client() as client:
                teacher_h, job_id, ok_id, _, _ = await self._fixture(client)
                query = await client.post(
                    "/api/v1/recommendations/query",
                    headers=teacher_h, json={"job_id": job_id},
                )
                self.assertEqual(query.status_code, 200, query.text)
                data = query.json()["data"]
                self.assertEqual(data["total"], 2)
                self.assertEqual(data["items"][0]["user_id"], ok_id)
                self.assertTrue(data["items"][0]["export_authorized"])

                custom = await client.post(
                    "/api/v1/recommendations/custom-resume",
                    headers=teacher_h,
                    json={"job_id": job_id, "student_id": ok_id},
                )
                self.assertEqual(custom.status_code, 200, custom.text)
                cdata = custom.json()["data"]
                self.assertIn("size: A4", cdata["html"])
                self.assertEqual(cdata["template"], "fixed_a4_single_page_v1")
                return {"query": 200, "custom_resume": 200,
                        "required_skills": len(data["required_skills"])}

        print("D4 query/custom-resume http:", asyncio.run(scenario()))

    def test_02_download_http_with_zip_and_event(self) -> None:
        async def scenario():
            async with self._client() as client:
                teacher_h, job_id, ok_id, denied_id, _ = await self._fixture(client)
                resp = await client.post(
                    "/api/v1/recommendations/download",
                    headers=teacher_h,
                    json={"job_id": job_id, "student_ids": [ok_id, denied_id]},
                )
                self.assertEqual(resp.status_code, 200, resp.text)
                data = resp.json()["data"]
                self.assertEqual(data["included_count"], 1)
                self.assertIn(denied_id, data["excluded_student_ids"])
                self.assertEqual(data["usage_event"]["event_type"],
                                 "resume_batch_download")
                raw = base64.b64decode(data["content_base64"])
                with zipfile.ZipFile(io.BytesIO(raw)) as archive:
                    self.assertIn("manifest.json", archive.namelist())
                    self.assertIn(f"resume_{ok_id}.html", archive.namelist())
                return {"download": 200, "included": 1, "bytes": data["bytes"]}

        print("D4 download http:", asyncio.run(scenario()))

    def test_03_auth_and_limits_http(self) -> None:
        async def scenario():
            async with self._client() as client:
                teacher_h, job_id, ok_id, _, denied_h = await self._fixture(client)

                # 未登录 401
                anon = await client.post(
                    "/api/v1/recommendations/query", json={"job_id": job_id})
                self.assertEqual(anon.status_code, 401, anon.text)

                # student 角色 403（查询 / 下载）
                forbidden = await client.post(
                    "/api/v1/recommendations/query",
                    headers=denied_h, json={"job_id": job_id})
                self.assertEqual(forbidden.status_code, 403, forbidden.text)
                self.assertEqual(forbidden.json()["code"], "E_FORBIDDEN")

                # 超 50 人 422
                ids = [f"usr_{i:016x}" for i in range(51)]
                too_many = await client.post(
                    "/api/v1/recommendations/download",
                    headers=teacher_h, json={"job_id": job_id, "student_ids": ids})
                self.assertEqual(too_many.status_code, 422, too_many.text)
                self.assertEqual(too_many.json()["code"], "E_TOO_MANY_STUDENTS")

                # 全部未授权 422
                no_auth = await client.post(
                    "/api/v1/recommendations/download",
                    headers=teacher_h,
                    json={"job_id": job_id, "student_ids": [f"usr_{'a' * 16}"]})
                self.assertEqual(no_auth.status_code, 422, no_auth.text)
                self.assertEqual(no_auth.json()["code"], "E_NO_AUTHORIZED_STUDENT")

                # 岗位不存在 404
                missing = await client.post(
                    "/api/v1/recommendations/query",
                    headers=teacher_h, json={"job_id": "job_" + "0" * 16})
                self.assertEqual(missing.status_code, 404, missing.text)
                return {"anon": 401, "forbidden": 403, "too_many": 422,
                        "no_auth": 422, "not_found": 404}

        print("D4 auth/limits http:", asyncio.run(scenario()))


if __name__ == "__main__":
    unittest.main(verbosity=2)
