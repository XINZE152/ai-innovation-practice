"""D6-01：P3 前端页面与静态资源回归（真实 httpx + ASGI，不做浏览器端 E2E）。

覆盖任务三.6 的最小测试集：
- `/resume.html` 200 且包含关键元素标识（表单 / iframe 预览 / PDF 结果区）；
- `/interview.html` 200 且包含关键元素标识（状态、当前问题、录音授权、Mock 标注）；
- 前端静态资源 10 项全部 200（`GET /` 与 4 个静态文件 + 6 个页面）；
- 安全自检：无 localStorage、无用 innerHTML 拼接、无硬编码密钥。
"""
from __future__ import annotations

import asyncio
import re
import secrets
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx

from app.main import create_app
from tests.db_test_helper import make_test_settings

STATIC_DIR = Path(__file__).resolve().parents[2] / "frontend" / "static"


class D6FrontendTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        data = Path(self._tmp.name)
        settings = make_test_settings(
            audio_temp_dir=str(data / "audio_tmp"),
        )
        self.app = create_app(settings)

    def _client(self):
        return httpx.AsyncClient(
            transport=httpx.ASGITransport(app=self.app),
            base_url="http://testserver",
        )

    # 1. P3 两个页面 200 + 关键元素
    def test_01_p3_pages_have_key_elements(self) -> None:
        async def scenario():
            async with self._client() as client:
                resume = await client.get("/resume.html")
                self.assertEqual(resume.status_code, 200, resume.text[:200])
                for marker in ('id="resume-form"', 'id="resume-preview"',
                               'id="pdf-result"', 'id="resume-id"', 'srcdoc'):
                    self.assertIn(marker, resume.text, f"resume.html 缺少 {marker}")

                interview = await client.get("/interview.html")
                self.assertEqual(interview.status_code, 200, interview.text[:200])
                for marker in ('id="interview-state"', 'id="interview-round"',
                               'id="next-question"', 'id="audio-consent"',
                               'id="mock-warning"', '需人工核对'):
                    self.assertIn(marker, interview.text,
                                  f"interview.html 缺少 {marker}")
                return {"resume.html": 200, "interview.html": 200,
                        "mock_notice": "需人工核对" in interview.text}

        print("D6 P3 pages:", asyncio.run(scenario()))

    # 2. 前端静态资源 10 项全部 200
    def test_02_static_regression_ten_assets(self) -> None:
        assets = ["/", "/static/js/api.js", "/static/css/app.css",
                  "/register.html", "/login.html", "/jobs.html", "/skills.html",
                  "/profile.html", "/resume.html", "/interview.html"]

        async def scenario():
            result = {}
            async with self._client() as client:
                for path in assets:
                    resp = await client.get(path)
                    result[path] = resp.status_code
                    self.assertEqual(resp.status_code, 200,
                                     f"{path} 返回 {resp.status_code}")
            return result

        result = asyncio.run(scenario())
        self.assertEqual(len(result), 10)
        print("D6 frontend static:", result)

    # 3. 安全自检（3.1 / 3.2 / 3.3）
    def test_03_frontend_security_selfcheck(self) -> None:
        pages = sorted(STATIC_DIR.glob("*.html"))
        scripts = sorted(STATIC_DIR.glob("js/*.js"))
        css = sorted(STATIC_DIR.glob("css/*.css"))
        files = pages + scripts + css
        self.assertGreaterEqual(len(pages), 9, "页面数少于预期")
        for path in files:
            text = path.read_text(encoding="utf-8")
            # 只禁止**实际访问** localStorage；注释里「不写 localStorage」不算违规
            self.assertIsNone(
                re.search(r"localStorage\s*[.\[]", text),
                f"{path.name} 实际访问了 localStorage",
            )
            # 只禁止**赋值**用法；注释里说明「不用 innerHTML」不算违规
            self.assertIsNone(
                re.search(r"\.innerHTML\s*=", text),
                f"{path.name} 使用 .innerHTML 赋值拼接内容",
            )
            self.assertNotIn("YOUR_", text, f"{path.name} 出现占位密钥")
            self.assertNotIn("sk-", text, f"{path.name} 形似硬编码密钥")
        # 令牌仅由 api.js 通过 sessionStorage 管理
        api_js = (STATIC_DIR / "js" / "api.js").read_text(encoding="utf-8")
        self.assertIn("sessionStorage", api_js)
        self.assertIn("Bearer ", api_js)

    # 4. FEAT-EXP-01：去向探索页与种子数据 + jobs.html JD 一键解析控件
    def test_04_feat_exp_01_explore_and_jd_paste(self) -> None:
        async def scenario():
            async with self._client() as client:
                explore = await client.get("/explore.html")
                self.assertEqual(explore.status_code, 200)
                for marker in ('id="grade-filters"', 'id="dest-list"', 'id="bm-list"', '非实时统计'):
                    self.assertIn(marker, explore.text)

                seed = await client.get("/static/data/explore_seed.json")
                self.assertEqual(seed.status_code, 200)
                data = seed.json()
                self.assertGreaterEqual(len(data.get("destinations", [])), 3)
                self.assertGreaterEqual(len(data.get("benchmarks", [])), 2)

                jobs = await client.get("/jobs.html")
                self.assertEqual(jobs.status_code, 200)
                for marker in ('id="jd-paste-raw"', 'id="jd-parse-btn"', 'id="jd-parse-skills"'):
                    self.assertIn(marker, jobs.text)

        asyncio.run(scenario())

    # 5. FEAT-PRF-01 & UI-POLISH-01：技能自评/快测合并至技能中心 + 登录/注册页隐藏返回首页 + 教师简报
    def test_05_feat_prf_01_quiz_and_teacher_brief(self) -> None:
        async def scenario():
            async with self._client() as client:
                skills = await client.get("/skills.html")
                self.assertEqual(skills.status_code, 200)
                for marker in (
                    'id="skill-tabs"',
                    'id="tab-btn-analyze"',
                    'id="tab-btn-self"',
                    'id="profile-form"',
                    'id="quiz-card"',
                    'id="quiz-skill"',
                    'id="quiz-submit-btn"',
                    'id="quiz-apply-btn"',
                ):
                    self.assertIn(marker, skills.text)

                profile = await client.get("/profile.html")
                self.assertEqual(profile.status_code, 200)
                self.assertIn("/skills.html?tab=self", profile.text)

                login = await client.get("/login.html")
                self.assertEqual(login.status_code, 200)
                self.assertNotIn("返回首页", login.text)

                register = await client.get("/register.html")
                self.assertEqual(register.status_code, 200)
                self.assertNotIn("返回首页", register.text)

                me = await client.get("/me.html")
                self.assertEqual(me.status_code, 200)
                for marker in ('id="board-brief-btn"', 'id="brief-card"', 'id="brief-missing-bars"', 'id="board-brief-print"'):
                    self.assertIn(marker, me.text)

        asyncio.run(scenario())

    # 6. Phase 1：简历导入回填、简历选择器与教师推荐话术（已按需求移除步骤条）
    def test_06_phase1_ux_and_resume_import(self) -> None:
        async def scenario():
            async with self._client() as client:
                resume = await client.get("/resume.html")
                self.assertEqual(resume.status_code, 200)
                self.assertNotIn('id="student-stepper"', resume.text)
                for marker in ('id="rb-import"', 'id="import-resume-raw"',
                               'id="import-resume-apply"', 'id="import-sync-skills"',
                               'id="recent-resume-select"', 'id="goto-interview-btn"'):
                    self.assertIn(marker, resume.text)

                interview = await client.get("/interview.html")
                self.assertEqual(interview.status_code, 200)
                self.assertNotIn('id="student-stepper"', interview.text)
                for marker in ('id="resume-picker"', 'id="report-goto-resume"'):
                    self.assertIn(marker, interview.text)

                me = await client.get("/me.html")
                self.assertEqual(me.status_code, 200)
                self.assertIn('id="board-copy-pitch"', me.text)

        asyncio.run(scenario())

    # 7. Phase 2：简历×JD逐项体检与预览密度切换（已按需求移除全站 Stepper）
    def test_07_phase2_jd_checkup_and_density(self) -> None:
        async def scenario():
            async with self._client() as client:
                resume = await client.get("/resume.html")
                self.assertEqual(resume.status_code, 200)
                for marker in ('id="tips-clear-btn"', 'id="density-bar"',
                               'id="jd-check-card"', 'id="jd-check-input"', 'id="jd-check-btn"'):
                    self.assertIn(marker, resume.text)

                profile = await client.get("/profile.html")
                self.assertEqual(profile.status_code, 200)
                self.assertNotIn('id="student-stepper"', profile.text)

                skills = await client.get("/skills.html")
                self.assertEqual(skills.status_code, 200)
                self.assertNotIn('id="student-stepper"', skills.text)

        asyncio.run(scenario())


if __name__ == "__main__":
    unittest.main(verbosity=2)
