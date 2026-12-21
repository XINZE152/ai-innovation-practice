"""D7-01：取证前风险排查（6 项，固化为可重跑的门禁）。

任务第二节要求「在取证开始前把能修的先修掉」，逐项检查如下 6 条：

1. 三事件端到端：注册 → 创建简历 → 完成面试 → 教师导出 CSV，
   该用户 `register` / `resume_created` / `interview_completed` 齐全，
   CSV 严格 5 列，`q5_three_events_recorded=true`；
2. 前端全链路：`/`、`/register.html`、`/login.html`、`/resume.html`、
   `/interview.html`、`/static/js/api.js`、`/static/css/app.css` 全部 200，
   且 `/api/v1/*` 仍优先于静态挂载；
3. API 全链路契约：register → login → resumes → interviews → audio →
   answers → interviews/{id} 每个响应都是统一信封（`code=OK` + `trace_id`）；
4. 数据持久化：users / jobs / profile / resumes / interviews / usage_events
   六个文件在「重启」（重建 Runtime）后可读回；文件损坏仍 fail-closed；
5. 音频合规：`consent=false` → 403 `E_AUDIO_CONSENT_REQUIRED`；
   临时音频转写后立即删除；`VOICE_PROVIDER=mock` → `production_enabled=false`；
6. 权限边界：学生访问 `/recommendations/*` 与 `/usage/export` → 403；
   未登录访问受保护接口 → 401。

本文件只用临时目录，不读写 `backend/.data/`，不产生任何真实取证记录。
"""
from __future__ import annotations

import asyncio
import csv
import io
import json
import secrets
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx

from app.config import Settings
from app.core.security import Role
from app.main import create_app
from app.services.runtime import build_runtime
from app.services.storage import StorageCorruptedError
from app.services.usage_events import Q5_EVENT_TYPES
from app.services.usage_service import CSV_COLUMNS

JD_TEXT = (
    "负责大模型应用开发，要求熟悉 Python、PyTorch 与 Transformer，"
    "了解 RAG 检索增强生成，具备 SQL 数据处理与团队协作能力。"
)
RESUME = {
    "title": "张三 - AI 算法实习生",
    "summary": "熟悉 Python 与大模型应用开发，参与过课程级 RAG 项目，"
               "具备数据处理与团队协作经验。",
    "skills": ["Python", "PyTorch", "RAG", "SQL"],
    "projects": [{"title": "AI 面试系统", "description": "负责后端接口与模型接入。"}],
    "education": "中国计量大学 人工智能专业",
}
# 长度 > 30 且含「数据」「%」→ 不触发追问，便于稳定推进到 completed
LONG_ANSWER = (
    "我在课程项目里用 3 组对照实验验证效果，准确率从 82% 提升到 91%，"
    "数据来自真实项目日志与人工标注，并记录了失败样本的原因。"
)


class D7RiskCheckTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.data_dir = Path(self._tmp.name)
        self.settings = Settings(
            session_secret=secrets.token_hex(32),
            llm_api_key=secrets.token_hex(16),
            pbkdf2_iterations=1_000,
            login_rate_limit=50,
            users_file=str(self.data_dir / "users.json"),
            jobs_file=str(self.data_dir / "jobs.json"),
            profile_file=str(self.data_dir / "profile.json"),
            resumes_file=str(self.data_dir / "resumes.json"),
            interviews_file=str(self.data_dir / "interviews.json"),
            audio_temp_dir=str(self.data_dir / "audio_tmp"),
            usage_events_file=str(self.data_dir / "usage_events.json"),
            allow_public_teacher_registration=True,
            # voice_provider 用默认 mock：正是取证前的真实形态
        )
        self.app = create_app(self.settings)

    def _client(self):
        return httpx.AsyncClient(
            transport=httpx.ASGITransport(app=self.app),
            base_url="http://testserver",
        )

    @staticmethod
    async def _login(client, account: str, role: str) -> dict:
        reg = await client.post("/api/v1/auth/register", json={
            "account": account, "password": "Test2024pass",
            "display_name": account, "role": role,
        })
        assert reg.status_code == 201, reg.text
        login = await client.post("/api/v1/auth/login", json={
            "account": account, "password": "Test2024pass",
        })
        data = login.json()["data"]
        return {
            "headers": {"Authorization": "Bearer " + data["access_token"]},
            "user_id": data["user"]["user_id"],
        }

    @staticmethod
    async def _resume(client, headers: dict) -> str:
        resp = await client.post("/api/v1/resumes", json=RESUME, headers=headers)
        assert resp.status_code == 201, resp.text
        return resp.json()["data"]["resume"]["resume_id"]

    @staticmethod
    async def _drive(client, headers: dict, interview_id: str, body: dict) -> dict:
        """把已有面试逐题作答推进到 completed。"""
        for _ in range(12):
            if body["interview"]["state"] == "completed":
                return body
            question = body["next_question"]
            assert question is not None, "未完成却无待答问题"
            answered = await client.post(
                f"/api/v1/interviews/{interview_id}/answers",
                json={"question_id": question["question_id"],
                      "answer_text": LONG_ANSWER},
                headers=headers,
            )
            assert answered.status_code == 200, answered.text
            body = answered.json()["data"]
        raise AssertionError("面试未在 12 次作答内进入 completed")

    @classmethod
    async def _complete(cls, client, headers: dict, resume_id: str | None) -> tuple:
        created = await client.post(
            "/api/v1/interviews", json={"resume_id": resume_id}, headers=headers
        )
        assert created.status_code == 201, created.text
        body = created.json()["data"]
        interview_id = body["interview"]["interview_id"]
        return interview_id, await cls._drive(client, headers, interview_id, body)

    # --- 1. 三事件端到端 ------------------------------------------------
    def test_01_three_events_end_to_end(self) -> None:
        async def scenario():
            async with self._client() as client:
                student = await self._login(
                    client, "stu" + secrets.token_hex(3), "student"
                )
                resume_id = await self._resume(client, student["headers"])
                interview_id, done = await self._complete(
                    client, student["headers"], resume_id
                )
                self.assertEqual(done["interview"]["state"], "completed")

                teacher = await self._login(
                    client, "tea" + secrets.token_hex(3), "teacher"
                )
                export = await client.get(
                    "/api/v1/usage/export", headers=teacher["headers"]
                )
                self.assertEqual(export.status_code, 200, export.text)
                data = export.json()["data"]
                rows = list(csv.reader(io.StringIO(data["csv"])))
                self.assertEqual(rows[0], list(CSV_COLUMNS))
                for row in rows[1:]:
                    self.assertEqual(len(row), len(CSV_COLUMNS))
                mine = [row for row in rows[1:] if row[2] == student["user_id"]]
                self.assertEqual(
                    sorted(row[1] for row in mine), sorted(Q5_EVENT_TYPES),
                    f"该用户三事件不齐：{mine}",
                )
                self.assertTrue(data["q5_three_events_recorded"])
                return {
                    "user_id": student["user_id"],
                    "my_events": len(mine),
                    "types": sorted(row[1] for row in mine),
                    "flag": data["q5_three_events_recorded"],
                    "interview_id": interview_id[:12],
                }

        print("D7 risk 01 three events:", asyncio.run(scenario()))

    # --- 2. 前端全链路（静态资源） --------------------------------------
    def test_02_frontend_assets_all_200(self) -> None:
        async def scenario():
            async with self._client() as client:
                targets = (
                    "/", "/register.html", "/login.html",
                    "/resume.html", "/interview.html",
                    "/static/js/api.js", "/static/css/app.css",
                )
                codes = {}
                for path in targets:
                    resp = await client.get(path)
                    codes[path] = resp.status_code
                    self.assertEqual(resp.status_code, 200, f"{path} 非 200")
                # API 仍优先于静态挂载：未登录 /me 是 401 统一信封，不是静态 404
                me = await client.get("/api/v1/auth/me")
                self.assertEqual(me.status_code, 401)
                self.assertEqual(me.json()["code"], "E_UNAUTHORIZED")
                codes["api_me_anon"] = me.status_code
                return codes

        print("D7 risk 02 frontend:", asyncio.run(scenario()))

    # --- 3. API 全链路契约（页面按钮对应的每个接口） --------------------
    def test_03_api_chain_contract(self) -> None:
        async def scenario():
            async with self._client() as client:
                student = await self._login(
                    client, "chain" + secrets.token_hex(3), "student"
                )
                headers = student["headers"]

                me = await client.get("/api/v1/auth/me", headers=headers)
                self.assertEqual(me.status_code, 200, me.text)

                resume_id = await self._resume(client, headers)

                html = await client.get(
                    f"/api/v1/resumes/{resume_id}/html", headers=headers
                )
                self.assertEqual(html.status_code, 200, html.text)
                self.assertIn("<html", html.json()["data"]["html"].lower())

                created = await client.post(
                    "/api/v1/interviews", json={"resume_id": resume_id},
                    headers=headers,
                )
                self.assertEqual(created.status_code, 201, created.text)
                interview_id = created.json()["data"]["interview"]["interview_id"]

                # 音频：先授权再上传（前端 interview.html 的 consent 勾选路径）
                audio = await client.post(
                    f"/api/v1/interviews/{interview_id}/audio",
                    headers=headers,
                    files={"audio": ("a.webm", b"RIFF" + b"\x00" * 64,
                                     "audio/webm")},
                    data={"consent": "true"},
                )
                self.assertEqual(audio.status_code, 200, audio.text)
                self.assertTrue(audio.json()["data"]["transcript"])
                self.assertTrue(audio.json()["data"]["temp_file_purged"])

                done = await self._drive(
                    client, headers, interview_id, created.json()["data"]
                )
                self.assertEqual(done["interview"]["state"], "completed")

                got = await client.get(
                    f"/api/v1/interviews/{interview_id}", headers=headers
                )
                self.assertEqual(got.status_code, 200, got.text)
                payload = got.json()
                self.assertEqual(payload["data"]["interview"]["state"], "completed")
                self.assertIsNone(payload["data"]["next_question"])
                for name, body in (("me", me.json()), ("html", html.json()),
                                   ("audio", audio.json()), ("get", payload)):
                    self.assertEqual(body["code"], "OK", name)
                    self.assertTrue(body.get("trace_id"), f"{name} 缺 trace_id")
                return {"me": 200, "resume": 201, "html": 200, "audio": 200,
                        "interview": 201, "get": 200, "state": "completed"}

        print("D7 risk 03 api chain:", asyncio.run(scenario()))

    # --- 4. 六个数据文件持久化 + 损坏 fail-closed -----------------------
    def test_04_six_files_persist_and_fail_closed(self) -> None:
        async def seed():
            async with self._client() as client:
                student = await self._login(
                    client, "persist" + secrets.token_hex(3), "student"
                )
                headers, user_id = student["headers"], student["user_id"]
                job = await client.post("/api/v1/jobs", headers=headers, json={
                    "company_name": "持久化科技有限公司",
                    "position_name": "AI 算法实习生",
                    "jd_text": JD_TEXT,
                })
                self.assertEqual(job.status_code, 201, job.text)
                profile = await client.put(
                    "/api/v1/profile/skills", headers=headers,
                    json={"skills": [{"skill_name": "Python", "level": 3},
                                     {"skill_name": "RAG", "level": 4}]},
                )
                self.assertEqual(profile.status_code, 200, profile.text)
                resume_id = await self._resume(client, headers)
                interview_id, _ = await self._complete(client, headers, resume_id)
                return {"user_id": user_id, "resume_id": resume_id,
                        "interview_id": interview_id}

        ids = asyncio.run(seed())

        names = ("users", "jobs", "profile", "resumes", "interviews",
                 "usage_events")
        existing = {
            name: (self.data_dir / f"{name}.json").is_file() for name in names
        }
        self.assertTrue(all(existing.values()), f"缺文件：{existing}")

        # 「重启」：重建 Runtime，全部从 JSON 文件读回
        restarted = build_runtime(self.settings)
        self.assertIsNotNone(restarted.auth.get_public(ids["user_id"]))
        self.assertEqual(len(restarted.jobs.store.by_creator(ids["user_id"])), 1)
        self.assertEqual(
            len(restarted.profile.get_by_user_id(ids["user_id"])["skills"]), 2
        )
        self.assertIsNotNone(restarted.resumes.latest_for_user(ids["user_id"]))
        principal = restarted.tokens.verify(
            restarted.tokens.issue(ids["user_id"], Role.STUDENT)
        )
        self.assertEqual(
            restarted.interviews.get(ids["interview_id"], principal)["interview"]["state"],
            "completed",
        )
        self.assertGreaterEqual(restarted.usage_export._events.count(), 3)

        # 损坏文件 fail-closed：绝不静默重建空库覆盖取证数据
        events_file = self.data_dir / "usage_events.json"
        events_file.write_text(json.dumps({"version": 1, "usage_events": "oops"}),
                               encoding="utf-8")
        with self.assertRaises(StorageCorruptedError):
            build_runtime(self.settings)
        print("D7 risk 04 persistence:", {"files": existing,
                                          "restart_readable": True,
                                          "corrupt_fail_closed": True})

    # --- 5. 音频合规 ----------------------------------------------------
    def test_05_audio_compliance(self) -> None:
        async def scenario():
            async with self._client() as client:
                student = await self._login(
                    client, "audio" + secrets.token_hex(3), "student"
                )
                headers = student["headers"]
                resume_id = await self._resume(client, headers)
                created = await client.post(
                    "/api/v1/interviews", json={"resume_id": resume_id},
                    headers=headers,
                )
                interview_id = created.json()["data"]["interview"]["interview_id"]

                denied = await client.post(
                    f"/api/v1/interviews/{interview_id}/audio",
                    headers=headers,
                    files={"audio": ("a.webm", b"RIFF" + b"\x00" * 32,
                                     "audio/webm")},
                    data={"consent": "false"},
                )
                self.assertEqual(denied.status_code, 403, denied.text)
                self.assertEqual(denied.json()["code"],
                                 "E_AUDIO_CONSENT_REQUIRED")

                ok = await client.post(
                    f"/api/v1/interviews/{interview_id}/audio",
                    headers=headers,
                    files={"audio": ("a.webm", b"RIFF" + b"\x00" * 64,
                                     "audio/webm")},
                    data={"consent": "true"},
                )
                self.assertEqual(ok.status_code, 200, ok.text)
                data = ok.json()["data"]
                self.assertTrue(data["temp_file_purged"])
                self.assertTrue(data["degraded"])  # Mock ASR 如实标记
                # 元数据只有白名单字段，不含音频原文 / 转写文本 / 密钥
                # （`bytes` 是字节数，不是音频内容，属白名单内的元数据）
                for forbidden in ("audio", "transcript", "api_key",
                                  "content", "path"):
                    self.assertNotIn(forbidden, data["metadata"])

                audio_dir = self.data_dir / "audio_tmp"
                leftover = sorted(p.name for p in audio_dir.glob("audio_*"))
                self.assertEqual(leftover, [], f"临时音频未删除：{leftover}")

                got = await client.get(
                    f"/api/v1/interviews/{interview_id}", headers=headers
                )
                gate = got.json()["data"]["production_gate"]
                self.assertFalse(gate["production_enabled"])
                self.assertEqual(gate["provider"], "mock")
                self.assertIn("fail-closed", gate["reason"])
                return {"consent_false": 403, "consent_true": 200,
                        "degraded": data["degraded"],
                        "temp_files_left": len(leftover),
                        "production_enabled": gate["production_enabled"]}

        print("D7 risk 05 audio:", asyncio.run(scenario()))

    # --- 6. 权限边界 ----------------------------------------------------
    def test_06_permission_boundaries(self) -> None:
        async def scenario():
            async with self._client() as client:
                student = await self._login(
                    client, "perm" + secrets.token_hex(3), "student"
                )
                headers = student["headers"]
                job = await client.post("/api/v1/jobs", headers=headers, json={
                    "company_name": "权限校验科技有限公司",
                    "position_name": "AI 算法实习生",
                    "jd_text": JD_TEXT,
                })
                job_id = job.json()["data"]["job"]["job_id"]

                anon = {
                    "me": (await client.get("/api/v1/auth/me")).status_code,
                    "resumes": (await client.post(
                        "/api/v1/resumes", json=RESUME)).status_code,
                    "usage": (await client.get(
                        "/api/v1/usage/export")).status_code,
                }
                for name, code in anon.items():
                    self.assertEqual(code, 401, f"{name} 未登录应为 401")

                forbidden = {
                    "query": (await client.post(
                        "/api/v1/recommendations/query",
                        json={"job_id": job_id}, headers=headers)).status_code,
                    "custom": (await client.post(
                        "/api/v1/recommendations/custom-resume",
                        json={"job_id": job_id,
                              "student_id": student["user_id"]},
                        headers=headers)).status_code,
                    "download": (await client.post(
                        "/api/v1/recommendations/download",
                        json={"job_id": job_id,
                              "student_ids": [student["user_id"]]},
                        headers=headers)).status_code,
                    "usage": (await client.get(
                        "/api/v1/usage/export", headers=headers)).status_code,
                }
                for name, code in forbidden.items():
                    self.assertEqual(code, 403, f"{name} 学生应为 403")
                return {"anon": anon, "student_forbidden": forbidden}

        print("D7 risk 06 permissions:", asyncio.run(scenario()))


if __name__ == "__main__":
    unittest.main(verbosity=2)
