"""P0 & P1 权限收紧与业务逻辑回归测试（真实 httpx + ASGI）。

覆盖：
- P0-1：教师注册邀请码门控与默认 fail-closed 拦截
- P0-2：教师预览定制简历强制校验 export_authorized（未授权返回 403）
- P0-4：公共岗位池 GET /api/v1/jobs 返回学生/校友/教师发布的全部岗位
- P0-5：学生端专属接口（profile/resumes/interviews）默认拦截 teacher/alumnus，支持配置放开
- P1-2：GET /api/v1/resumes/mine 与 GET /api/v1/interviews/mine 仅返回本人记录
- P1-3：POST /api/v1/auth/change-password 与教师 POST /api/v1/auth/reset-password（仅可重置学生）
- P1-4：教师 POST /api/v1/auth/batch-import 不计入 Q5 register，学生首次登录时幂等补记一次
- P1-5：默认 TOKEN_TTL_SECONDS 为 28800（8 小时）
"""
from __future__ import annotations

import asyncio
import csv
import io
import secrets
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import httpx

from app.config import Settings
from app.main import create_app
from helpers import TempDataMixin

SAMPLE_JD = (
    "招聘数据分析实习生，要求熟练掌握 Python、SQL、Pandas、Excel、Tableau，"
    "能够独立完成数据清洗、指标拆解与可视化周报输出，具备良好的跨团队沟通能力。"
)


class P0P1RbacAndSecurityTests(TempDataMixin, unittest.TestCase):
    def _build_app(self, **overrides):
        return create_app(self.settings(**overrides))

    def _client(self, app):
        return httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://testserver",
        )

    async def _register(
        self,
        client,
        account: str,
        role: str,
        password: str = "Pass1234!",
        display_name: str = "测试用户",
        **extra,
    ):
        payload = {
            "account": account,
            "password": password,
            "display_name": display_name,
            "role": role,
            **extra,
        }
        return await client.post("/api/v1/auth/register", json=payload)

    async def _login_headers(self, client, account: str, password: str = "Pass1234!"):
        resp = await client.post(
            "/api/v1/auth/login",
            json={"account": account, "password": password},
        )
        self.assertEqual(resp.status_code, 200, resp.text)
        token = resp.json()["data"]["access_token"]
        return {"Authorization": f"Bearer {token}"}

    # P0-1：默认 fail-closed 拦截教师公开注册；配置邀请码后校验通过才放行
    def test_01_teacher_registration_invite_gate(self) -> None:
        app_closed = self._build_app(
            allow_public_teacher_registration=False,
            teacher_invite_code="",
        )

        async def scenario_closed():
            async with self._client(app_closed) as client:
                r = await self._register(client, "t_blocked_" + secrets.token_hex(3), "teacher")
                self.assertEqual(r.status_code, 403, r.text)
                self.assertEqual(r.json()["code"], "E_FORBIDDEN")

                # 学生注册不受影响
                s = await self._register(client, "s_ok_" + secrets.token_hex(3), "student")
                self.assertEqual(s.status_code, 201, s.text)

        asyncio.run(scenario_closed())

        invite = "INV-" + secrets.token_hex(4)
        app_invite = self._build_app(
            allow_public_teacher_registration=False,
            teacher_invite_code=invite,
        )

        async def scenario_invite():
            async with self._client(app_invite) as client:
                r_no_code = await self._register(client, "t_nocode_" + secrets.token_hex(3), "teacher")
                self.assertEqual(r_no_code.status_code, 403, r_no_code.text)

                r_bad_code = await self._register(
                    client, "t_bad_" + secrets.token_hex(3), "teacher", invite_code="WRONG"
                )
                self.assertEqual(r_bad_code.status_code, 403, r_bad_code.text)

                r_ok = await self._register(
                    client, "t_good_" + secrets.token_hex(3), "teacher", invite_code=invite
                )
                self.assertEqual(r_ok.status_code, 201, r_ok.text)

        asyncio.run(scenario_invite())

    # P0-2：教师预览定制简历必须校验 export_authorized
    def test_02_custom_resume_requires_export_authorization(self) -> None:
        app = self._build_app()

        async def scenario():
            async with self._client(app) as client:
                t_acc = "t_" + secrets.token_hex(3)
                s_denied_acc = "s_no_" + secrets.token_hex(3)
                s_ok_acc = "s_yes_" + secrets.token_hex(3)

                r_t = await self._register(client, t_acc, "teacher", display_name="张老师")
                r_s1 = await self._register(client, s_denied_acc, "student", display_name="未授权学生")
                r_s2 = await self._register(client, s_ok_acc, "student", display_name="已授权学生")
                self.assertEqual(r_t.status_code, 201, r_t.text)
                self.assertEqual(r_s1.status_code, 201, r_s1.text)
                self.assertEqual(r_s2.status_code, 201, r_s2.text)

                s_denied_id = r_s1.json()["data"]["user"]["user_id"]
                s_ok_id = r_s2.json()["data"]["user"]["user_id"]

                th = await self._login_headers(client, t_acc)
                sh_denied = await self._login_headers(client, s_denied_acc)
                sh_ok = await self._login_headers(client, s_ok_acc)

                # 教师录入岗位
                job_resp = await client.post(
                    "/api/v1/jobs",
                    headers=th,
                    json={
                        "company_name": "示例科技",
                        "position_name": "数据分析实习生",
                        "jd_text": SAMPLE_JD,
                    },
                )
                self.assertEqual(job_resp.status_code, 201, job_resp.text)
                job_id = job_resp.json()["data"]["job"]["job_id"]

                # s_denied 显式关闭 export_authorized
                p1 = await client.put(
                    "/api/v1/profile/skills",
                    headers=sh_denied,
                    json={
                        "skills": [{"skill_name": "Python", "level": 4}, {"skill_name": "SQL", "level": 3}],
                        "export_authorized": False,
                    },
                )
                self.assertEqual(p1.status_code, 200, p1.text)

                # s_ok 开启 export_authorized 并填写 available_period
                p2 = await client.put(
                    "/api/v1/profile/skills",
                    headers=sh_ok,
                    json={
                        "skills": [{"skill_name": "Python", "level": 4}, {"skill_name": "SQL", "level": 4}],
                        "export_authorized": True,
                        "available_period": "2026暑期",
                    },
                )
                self.assertEqual(p2.status_code, 200, p2.text)
                self.assertEqual(p2.json()["data"]["available_period"], "2026暑期")

                # 教师预览未授权学生 -> 403
                r_denied = await client.post(
                    "/api/v1/recommendations/custom-resume",
                    headers=th,
                    json={"student_id": s_denied_id, "job_id": job_id},
                )
                self.assertEqual(r_denied.status_code, 403, r_denied.text)
                self.assertEqual(r_denied.json()["code"], "E_FORBIDDEN")

                # 教师预览已授权学生 -> 200
                r_ok = await client.post(
                    "/api/v1/recommendations/custom-resume",
                    headers=th,
                    json={"student_id": s_ok_id, "job_id": job_id},
                )
                self.assertEqual(r_ok.status_code, 200, r_ok.text)
                self.assertIn("已授权学生", r_ok.json()["data"]["html"])
                self.assertEqual(r_ok.json()["data"]["template"], "fixed_a4_single_page_v1")

        asyncio.run(scenario())

    # P0-4：公共岗位池 GET /api/v1/jobs 汇总多角色岗位
    def test_03_public_job_pool(self) -> None:
        app = self._build_app()

        async def scenario():
            async with self._client(app) as client:
                t_acc = "t_" + secrets.token_hex(3)
                a_acc = "a_" + secrets.token_hex(3)
                s_acc = "s_" + secrets.token_hex(3)
                for u, r in ((t_acc, "teacher"), (a_acc, "alumnus"), (s_acc, "student")):
                    self.assertEqual((await self._register(client, u, r)).status_code, 201)

                th = await self._login_headers(client, t_acc)
                ah = await self._login_headers(client, a_acc)
                sh = await self._login_headers(client, s_acc)

                # 未登录访问 401
                anon = await client.get("/api/v1/jobs")
                self.assertEqual(anon.status_code, 401)

                # 三种角色各录一条岗位
                for hdr, pos in ((th, "教师内推岗"), (ah, "校友内推岗"), (sh, "学生自录岗")):
                    resp = await client.post(
                        "/api/v1/jobs",
                        headers=hdr,
                        json={"company_name": "测试公司", "position_name": pos, "jd_text": SAMPLE_JD},
                    )
                    self.assertEqual(resp.status_code, 201, resp.text)

                # 学生/教师/校友均可读取全部 3 条公共岗位
                for hdr in (sh, th, ah):
                    pool = await client.get("/api/v1/jobs", headers=hdr)
                    self.assertEqual(pool.status_code, 200, pool.text)
                    positions = [item["position_name"] for item in pool.json()["data"]["items"]]
                    self.assertEqual(len(positions), 3)
                    self.assertIn("教师内推岗", positions)
                    self.assertIn("校友内推岗", positions)
                    self.assertIn("学生自录岗", positions)

        asyncio.run(scenario())

    # P0-5：学生专属接口默认拦截 teacher/alumnus，配置 student_feature_allowed_roles 可放开
    def test_04_student_only_apis_rbac_and_configurable_override(self) -> None:
        app_strict = self._build_app()

        async def scenario_strict():
            async with self._client(app_strict) as client:
                t_acc = "t_" + secrets.token_hex(3)
                a_acc = "a_" + secrets.token_hex(3)
                self.assertEqual((await self._register(client, t_acc, "teacher")).status_code, 201)
                self.assertEqual((await self._register(client, a_acc, "alumnus")).status_code, 201)
                th = await self._login_headers(client, t_acc)
                ah = await self._login_headers(client, a_acc)

                for hdr in (th, ah):
                    self.assertEqual((await client.get("/api/v1/profile/skills", headers=hdr)).status_code, 403)
                    self.assertEqual(
                        (
                            await client.put(
                                "/api/v1/profile/skills",
                                headers=hdr,
                                json={"skills": [{"skill_name": "Python", "level": 3}]},
                            )
                        ).status_code,
                        403,
                    )
                    self.assertEqual((await client.get("/api/v1/resumes/mine", headers=hdr)).status_code, 403)
                    self.assertEqual(
                        (
                            await client.post(
                                "/api/v1/resumes",
                                headers=hdr,
                                json={"title": "测试简历", "summary": "简介", "skills": ["Python"]},
                            )
                        ).status_code,
                        403,
                    )
                    self.assertEqual((await client.get("/api/v1/interviews/mine", headers=hdr)).status_code, 403)
                    self.assertEqual(
                        (await client.post("/api/v1/interviews", headers=hdr, json={})).status_code,
                        403,
                    )

        asyncio.run(scenario_strict())

        # 配置允许 teacher 体验学生端接口
        app_demo = self._build_app(student_feature_allowed_roles=("student", "teacher"))

        async def scenario_demo():
            async with self._client(app_demo) as client:
                t_acc = "t_demo_" + secrets.token_hex(3)
                self.assertEqual((await self._register(client, t_acc, "teacher")).status_code, 201)
                th = await self._login_headers(client, t_acc)
                self.assertEqual((await client.get("/api/v1/profile/skills", headers=th)).status_code, 200)
                self.assertEqual((await client.get("/api/v1/resumes/mine", headers=th)).status_code, 200)
                self.assertEqual((await client.get("/api/v1/interviews/mine", headers=th)).status_code, 200)

        asyncio.run(scenario_demo())

    # P1-2：/resumes/mine 与 /interviews/mine 隔离本人数据
    def test_05_resumes_and_interviews_mine_isolation(self) -> None:
        app = self._build_app()

        async def scenario():
            async with self._client(app) as client:
                s1 = "s1_" + secrets.token_hex(3)
                s2 = "s2_" + secrets.token_hex(3)
                self.assertEqual((await self._register(client, s1, "student")).status_code, 201)
                self.assertEqual((await self._register(client, s2, "student")).status_code, 201)
                h1 = await self._login_headers(client, s1)
                h2 = await self._login_headers(client, s2)

                r1 = await client.post(
                    "/api/v1/resumes",
                    headers=h1,
                    json={"title": "数据岗简历A", "summary": "熟悉数据分析", "skills": ["Python", "SQL"]},
                )
                self.assertEqual(r1.status_code, 201, r1.text)
                rid1 = r1.json()["data"]["resume"]["resume_id"]

                i1 = await client.post(
                    "/api/v1/interviews",
                    headers=h1,
                    json={"resume_id": rid1, "mode": "voice"},
                )
                self.assertEqual(i1.status_code, 201, i1.text)
                iid1 = i1.json()["data"]["interview"]["interview_id"]

                # s1 能看到自己的简历和面试
                m_res1 = await client.get("/api/v1/resumes/mine", headers=h1)
                self.assertEqual(m_res1.status_code, 200, m_res1.text)
                self.assertEqual([x["resume_id"] for x in m_res1.json()["data"]["items"]], [rid1])

                m_int1 = await client.get("/api/v1/interviews/mine", headers=h1)
                self.assertEqual(m_int1.status_code, 200, m_int1.text)
                self.assertEqual([x["interview_id"] for x in m_int1.json()["data"]["items"]], [iid1])

                # s2 看不到 s1 的记录
                m_res2 = await client.get("/api/v1/resumes/mine", headers=h2)
                self.assertEqual(m_res2.status_code, 200)
                self.assertEqual(m_res2.json()["data"]["items"], [])

                m_int2 = await client.get("/api/v1/interviews/mine", headers=h2)
                self.assertEqual(m_int2.status_code, 200)
                self.assertEqual(m_int2.json()["data"]["items"], [])

        asyncio.run(scenario())

    # P1-3：本人改密 + 教师重置学生密码（禁止重置教师、禁止非教师调用）
    def test_06_change_password_and_teacher_reset_password(self) -> None:
        app = self._build_app()

        async def scenario():
            async with self._client(app) as client:
                t1 = "t1_" + secrets.token_hex(3)
                t2 = "t2_" + secrets.token_hex(3)
                s1 = "s1_" + secrets.token_hex(3)
                for u, r in ((t1, "teacher"), (t2, "teacher"), (s1, "student")):
                    self.assertEqual((await self._register(client, u, r)).status_code, 201)

                th1 = await self._login_headers(client, t1)
                sh1 = await self._login_headers(client, s1)

                # 1) 旧密码错误 -> 401
                bad_chg = await client.post(
                    "/api/v1/auth/change-password",
                    headers=sh1,
                    json={"old_password": "WrongPassword1", "new_password": "NewPass5678!"},
                )
                self.assertEqual(bad_chg.status_code, 401, bad_chg.text)

                # 2) 本人修改密码成功，旧密码失效、新密码生效
                ok_chg = await client.post(
                    "/api/v1/auth/change-password",
                    headers=sh1,
                    json={"old_password": "Pass1234!", "new_password": "NewPass5678!"},
                )
                self.assertEqual(ok_chg.status_code, 200, ok_chg.text)
                old_login = await client.post("/api/v1/auth/login", json={"account": s1, "password": "Pass1234!"})
                self.assertEqual(old_login.status_code, 401)
                new_login = await client.post("/api/v1/auth/login", json={"account": s1, "password": "NewPass5678!"})
                self.assertEqual(new_login.status_code, 200)

                # 3) 学生调用重置密码 -> 403
                s_reset = await client.post(
                    "/api/v1/auth/reset-password",
                    headers=sh1,
                    json={"account": s1, "new_password": "Reset9999!"},
                )
                self.assertEqual(s_reset.status_code, 403)

                # 4) 教师尝试重置其他教师密码 -> 403
                t_reset_t = await client.post(
                    "/api/v1/auth/reset-password",
                    headers=th1,
                    json={"account": t2, "new_password": "Reset9999!"},
                )
                self.assertEqual(t_reset_t.status_code, 403, t_reset_t.text)

                # 5) 教师重置学生密码 -> 200，新密码可登录
                t_reset_s = await client.post(
                    "/api/v1/auth/reset-password",
                    headers=th1,
                    json={"account": s1, "new_password": "Reset9999!"},
                )
                self.assertEqual(t_reset_s.status_code, 200, t_reset_s.text)
                after_reset = await client.post("/api/v1/auth/login", json={"account": s1, "password": "Reset9999!"})
                self.assertEqual(after_reset.status_code, 200)

        asyncio.run(scenario())

    # P1-4：教师批量导入学生不提前计入 Q5 register，学生首次登录幂等补记一次
    def test_07_batch_import_and_deferred_q5_register_event(self) -> None:
        app = self._build_app()

        async def scenario():
            async with self._client(app) as client:
                t1 = "t_imp_" + secrets.token_hex(3)
                self.assertEqual((await self._register(client, t1, "teacher")).status_code, 201)
                th = await self._login_headers(client, t1)

                u_a = "stu_a_" + secrets.token_hex(3)
                u_b = "stu_b_" + secrets.token_hex(3)
                imp = await client.post(
                    "/api/v1/auth/batch-import",
                    headers=th,
                    json={
                        "students": [
                            {"account": u_a, "password": "InitPass1!", "display_name": "学生甲", "grade": "大三"},
                            {"account": u_b, "password": "InitPass1!", "display_name": "学生乙", "grade": "大三"},
                            {"account": u_a, "password": "InitPass1!", "display_name": "学生甲", "grade": "大三"},
                        ]
                    },
                )
                self.assertEqual(imp.status_code, 200, imp.text)
                imp_data = imp.json()["data"]
                self.assertEqual(imp_data["created"], 2)
                self.assertEqual(imp_data["skipped"], 1)
                self.assertEqual(imp_data["failed"], 0)
                uid_a = next(r["user_id"] for r in imp_data["results"] if r["account"] == u_a and r["status"] == "ok")
                uid_b = next(r["user_id"] for r in imp_data["results"] if r["account"] == u_b and r["status"] == "ok")

                def _register_user_ids(csv_text: str):
                    rows = list(csv.reader(io.StringIO(csv_text)))
                    return [row[2] for row in rows[1:] if len(row) >= 3 and row[1] == "register"]

                # 导入后立即查 Q5：u_a / u_b 未登录故不计入 register
                usage_before = await client.get("/api/v1/usage/export", headers=th)
                self.assertEqual(usage_before.status_code, 200, usage_before.text)
                reg_before = _register_user_ids(usage_before.json()["data"]["csv"])
                self.assertNotIn(uid_a, reg_before)
                self.assertNotIn(uid_b, reg_before)

                # u_a 登录两次 -> 只应补记 1 条 register 事件（幂等）
                await self._login_headers(client, u_a, "InitPass1!")
                await self._login_headers(client, u_a, "InitPass1!")

                usage_after = await client.get("/api/v1/usage/export", headers=th)
                reg_after = _register_user_ids(usage_after.json()["data"]["csv"])
                self.assertEqual(reg_after.count(uid_a), 1)
                self.assertNotIn(uid_b, reg_after)

        asyncio.run(scenario())

    # P1-5：默认 Token 有效期提升至 8 小时（28800 秒）
    def test_08_default_token_ttl_is_8_hours(self) -> None:
        self.assertEqual(self.settings().token_ttl_seconds, 28800)


if __name__ == "__main__":
    unittest.main(verbosity=2)
