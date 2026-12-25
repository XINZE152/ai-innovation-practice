"""E2E-01：Playwright 真实浏览器端到端点击测试。

目标：用真实 Chromium 走完「注册 → 登录 → 生成简历（含预览与 PDF 下载）→ 语音模拟面试
（作答至 completed）」整条前端链路，并在关键节点截图，最后用真实落盘的 `usage_events.json`
断言 Q5 三事件（register / resume_created / interview_completed）齐全。

设计要点（对齐 `PROJECT_RULES.md` 7.1 与 3.2）：
- **真实进程**：在 setUpClass 启动一个真实 `uvicorn` 子进程（随机空闲端口），由它同时托管
  静态页面与 `/api/v1/*`，浏览器通过 HTTP 访问——不是 ASGI 内存传输，也不是 mock。
- **不污染真实数据**：全部 7 个数据文件路径与音频临时目录通过环境变量指向 `tempfile` 临时
  目录，`backend/.data/` 全程不被写入；测试结束自动清理（含下载的 PDF）。
- **不写真实凭证**：`SESSION_SECRET` / `LLM_API_KEY` 用 `secrets.token_hex()` 动态生成，
  `LLM_PROVIDER` / `VOICE_PROVIDER` 强制 mock。
- **不改业务代码**：前端元素均已具备 id（项目经历输入框用结构选择器定位），未新增
  `data-testid`，未改动任何 HTML/JS/CSS。
- **证据留存**：三张截图写入 `docs/证据/`（该目录已被 `.gitignore` 忽略，不进公开仓库）。

运行方式：
    python -m unittest discover -s backend/tests -p "test_e2e_playwright.py" -v
"""
from __future__ import annotations

import json
import os
import secrets
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BACKEND = ROOT / "backend"
# 单独跑本文件时（discover 以 backend/tests 为顶层）`app` 包可能不在 sys.path，
# 显式补上，保证「单跑」与「全量 discover」两种方式都能导入。
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from app.services.usage_events import Q5_EVENT_TYPES, UsageEventStore  # noqa: E402
from tests.db_test_helper import make_test_settings  # noqa: E402

EVIDENCE_DIR = ROOT / "docs" / "证据"
VERIFY_SCRIPT = BACKEND / "scripts" / "verify_q5_evidence.py"

E2E_ACCOUNT = "e2e_demo_01"
E2E_PASSWORD = "E2ePass2026"
E2E_DISPLAY_NAME = "E2E 演示同学"

# 作答 ≥30 字且含「结果/数据」标记 → 不会触发服务端追问，6 次作答即可走完一面 + 二面
ANSWER_TEXT = (
    "我在课程项目里负责后端接口，用 FastAPI 实现了 19 条路径，"
    "压测结果显示平均响应 80 毫秒，比改造前快了 3 倍。"
)

SHOT_LOGIN = "E2E_截图_登录成功.png"
SHOT_RESUME = "E2E_截图_简历预览.png"
SHOT_INTERVIEW = "E2E_截图_面试完成.png"
# FEATURE-GAP-01 新增功能卡片的取证截图（仍属同一个 E2E 用例）
SHOT_GAP = "E2E_截图_技能差距.png"
SHOT_BOARD = "E2E_截图_教师看板.png"


def _free_port() -> int:
    """取一个空闲端口（先让内核分配，再释放归还）。"""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


class E2EPlaywrightTest(unittest.TestCase):
    """单条端到端用例：一条真实用户旅程 + 三张截图 + Q5 三事件核对。"""

    proc: subprocess.Popen
    playwright = None
    browser = None

    # ------------------------------------------------------------------ setup
    @classmethod
    def setUpClass(cls) -> None:
        from playwright.sync_api import sync_playwright  # 缺失即报错，不用 skip 掩盖

        cls.port = _free_port()
        cls.base_url = f"http://127.0.0.1:{cls.port}"
        cls.data_dir = tempfile.TemporaryDirectory(prefix="e2e_data_")
        cls.log_dir = tempfile.TemporaryDirectory(prefix="e2e_log_")
        cls.data = Path(cls.data_dir.name)
        cls.server_log = Path(cls.log_dir.name) / "uvicorn.log"

        cls.teacher_invite_code = secrets.token_hex(12)
        cls.test_settings = make_test_settings(
            reset=True,
            teacher_invite_code=cls.teacher_invite_code,
            audio_temp_dir=str(cls.data / "audio_tmp"),
        )

        env = os.environ.copy()
        env.update(
            {
                "SESSION_SECRET": cls.test_settings.session_secret,
                "LLM_API_KEY": cls.test_settings.llm_api_key,
                "TEACHER_INVITE_CODE": cls.teacher_invite_code,
                "MYSQL_HOST": cls.test_settings.mysql_host,
                "MYSQL_PORT": str(cls.test_settings.mysql_port),
                "MYSQL_USER": cls.test_settings.mysql_user,
                "MYSQL_PASSWORD": cls.test_settings.mysql_password,
                "MYSQL_DATABASE": cls.test_settings.mysql_database,
                "LLM_PROVIDER": "mock",
                "VOICE_PROVIDER": "mock",
                "PDF_ENGINE": "playwright",
                "APP_ENV": "test-e2e",
                "PBKDF2_ITERATIONS": "1000",
                "LOGIN_RATE_LIMIT": "50",
                "AUDIO_TEMP_DIR": str(cls.data / "audio_tmp"),
            }
        )

        handle = cls.server_log.open("w", encoding="utf-8")
        cls._log_handle = handle
        cls.proc = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "uvicorn",
                "app.main:create_app",
                "--factory",
                "--app-dir",
                str(BACKEND),
                "--host",
                "127.0.0.1",
                "--port",
                str(cls.port),
                "--log-level",
                "warning",
            ],
            cwd=str(ROOT),
            env=env,
            stdout=handle,
            stderr=subprocess.STDOUT,
            text=True,
        )

        try:
            cls._wait_until_ready()
            cls.playwright = sync_playwright().start()
            cls.browser = cls.playwright.chromium.launch(headless=True)
        except BaseException:
            cls._stop_server()
            cls.data_dir.cleanup()
            cls.log_dir.cleanup()
            raise

        EVIDENCE_DIR.mkdir(parents=True, exist_ok=True)

    @classmethod
    def _wait_until_ready(cls, timeout: float = 60.0) -> None:
        """轮询到「匿名 /auth/me 返回 401」即视为服务就绪（说明路由与静态挂载都已生效）。"""
        deadline = time.time() + timeout
        last_error = ""
        while time.time() < deadline:
            if cls.proc.poll() is not None:
                tail = cls._server_log_tail()
                raise RuntimeError(f"uvicorn 启动即退出（退出码 {cls.proc.returncode}）：\n{tail}")
            try:
                with urllib.request.urlopen(
                    f"{cls.base_url}/api/v1/auth/me", timeout=2
                ) as resp:
                    last_error = f"status={resp.status}"
            except urllib.error.HTTPError as exc:
                if exc.code == 401:
                    return
                last_error = f"status={exc.code}"
            except Exception as exc:  # 连接被拒等，继续等
                last_error = f"{type(exc).__name__}: {exc}"
            time.sleep(0.2)
        raise RuntimeError(f"uvicorn 在 {timeout}s 内未就绪（最后状态：{last_error}）\n{cls._server_log_tail()}")

    @classmethod
    def _server_log_tail(cls, limit: int = 60) -> str:
        try:
            lines = cls.server_log.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            return "（服务日志不可读）"
        return "\n".join(lines[-limit:]) or "（服务日志为空）"

    @classmethod
    def _stop_server(cls) -> None:
        proc = getattr(cls, "proc", None)
        if proc is not None and proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=15)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=10)
        handle = getattr(cls, "_log_handle", None)
        if handle is not None and not handle.closed:
            handle.close()

    @classmethod
    def tearDownClass(cls) -> None:
        if cls.browser is not None:
            cls.browser.close()
        if cls.playwright is not None:
            cls.playwright.stop()
        cls._stop_server()
        # 临时数据（users/resumes/interviews/usage_events/下载的 PDF）与日志一并清理
        cls.data_dir.cleanup()
        cls.log_dir.cleanup()

    # ------------------------------------------------------------------ helpers
    def _shot(self, name: str) -> str:
        path = EVIDENCE_DIR / name
        self.page.screenshot(path=str(path), full_page=True)
        return str(path)

    def _answer_until_completed(self, max_steps: int = 20) -> int:
        """提交作答直到 `#interview-state` 变为「已完成」，返回实际作答次数。"""
        steps = 0
        while steps < max_steps:
            state = self.page.inner_text("#interview-state")
            if "已完成" in state:
                return steps
            question = self.page.inner_text("#next-question")
            self.assertTrue(
                len(question) > 10 and "尚未开始" not in question,
                f"第 {steps + 1} 次作答前没有拿到问题：{question!r}",
            )
            self.page.fill("#answer-text", ANSWER_TEXT)
            self.page.click("#answer-btn")
            # 成功提交后前端会清空输入框；完成态则由状态文案体现
            self.page.wait_for_function(
                """() => {
                    const box = document.getElementById('answer-text');
                    const state = document.getElementById('interview-state');
                    return (box && box.value === '') || (state && state.textContent.includes('已完成'));
                }""",
                timeout=30_000,
            )
            msg = self.page.inner_text("#msg")
            self.assertNotIn("失败", msg, f"第 {steps + 1} 次作答被服务端拒绝：{msg}")
            steps += 1
        self.fail(f"作答 {max_steps} 次仍未进入 completed 状态")

    # ------------------------------------------------------------------- test
    def test_01_full_user_journey_and_q5_events(self) -> None:
        # 视口高于页面高度：整页截图不会因 sticky 导航在页面中部重复渲染
        context = self.browser.new_context(accept_downloads=True, viewport={"width": 1366, "height": 1200})
        self.addCleanup(context.close)
        page = context.new_page()
        self.page = page
        page.set_default_timeout(30_000)
        page.set_default_navigation_timeout(30_000)

        # 1) 服务可达：首页与静态资源由同一个 uvicorn 同时提供
        resp = page.goto(f"{self.base_url}/", wait_until="domcontentloaded")
        self.assertEqual(200, resp.status)
        self.assertIn("职业发展助手", page.inner_text(".brand"))

        # 2) 注册 → 自动登录并跳转首页
        page.goto(f"{self.base_url}/register.html")
        page.fill("#account", E2E_ACCOUNT)
        page.fill("#password", E2E_PASSWORD)
        page.fill("#confirm_password", E2E_PASSWORD)
        page.fill("#display_name", E2E_DISPLAY_NAME)
        page.select_option("#role", "student")
        page.fill("#email", "e2e_demo_01@example.com")
        page.click("#submit-btn")
        page.wait_for_selector("#nav-user .nav-name", timeout=20_000)

        # 3) 首页确认登录态（导航栏出现显示名称，左下角入口显示用户名），截图 ①
        self.assertIn(E2E_DISPLAY_NAME, page.inner_text("#nav-user"))
        nav_items = page.locator("#site-nav a").all_inner_texts()
        self.assertIn("AI 简历", nav_items)
        self.assertNotIn("注册", nav_items)
        self.assertNotIn("登录", nav_items)
        self.assertIn(E2E_DISPLAY_NAME, page.inner_text("#sidebar-foot"))
        shot_login = self._shot(SHOT_LOGIN)

        # 5) 生成简历：标题 + 简介 + 2 个技能 + 1 段项目经历 + 教育经历（QA-FIX-02 单模块聚焦模式）
        page.goto(f"{self.base_url}/resume.html")
        page.wait_for_selector("#nav-user .nav-name", timeout=20_000)
        page.fill("#title", "张新洋 - AI 应用开发实习生")
        page.click('.rb-mod-card[data-mod-key="intro"] .rb-mod-name')
        self.assertTrue(page.locator("#rb-intro").is_visible())
        self.assertFalse(page.locator("#rb-edu").is_visible())
        page.fill("#summary", "人工智能专业应届生，熟悉 FastAPI 后端与大模型应用落地，做过 3 个可演示项目。")
        page.click('.rb-mod-card[data-mod-key="skill"] .rb-mod-name')
        for skill in ("Python", "FastAPI"):
            page.fill("#skill-input", skill)
            page.click("#add-skill-btn")
        page.click('.rb-mod-card[data-mod-key="project"] .rb-mod-name')
        page.click("#add-project-btn")
        page.fill("#project-list div input", "AI 赋能职业发展平台")
        page.fill(
            "#project-list div textarea",
            "独立完成后端 19 条接口与接口契约，Playwright 渲染 A4 单页 PDF，105 项单元测试全通过。",
        )
        page.click('.rb-mod-card[data-mod-key="edu"] .rb-mod-name')
        page.fill("#education", "中国计量大学 人工智能 本科 2023-2027")
        page.click("#save-btn")
        page.wait_for_function(
            "() => document.getElementById('msg').textContent.includes('保存成功')",
            timeout=30_000,
        )
        page.click('.rb-mod-card[data-mod-key="basic"] .rb-mod-name')
        resume_id = page.input_value("#resume-id")
        self.assertTrue(resume_id.startswith("res_"), f"未拿到 resume_id：{resume_id!r}")

        # 6) 预览：iframe srcdoc 由服务端模板渲染，非空即视为出现预览结果
        page.wait_for_function(
            """() => {
                const f = document.getElementById('resume-preview');
                return f && typeof f.srcdoc === 'string' && f.srcdoc.length > 500;
            }""",
            timeout=30_000,
        )
        self.assertIn("Python", page.frame_locator("#resume-preview").locator("body").inner_text())
        self.assertIn("估算页数", page.inner_text("#page-info"))
        shot_resume = self._shot(SHOT_RESUME)

        # 7) 导出 PDF：必须触发真实下载，且文件是有效 PDF
        with page.expect_download(timeout=60_000) as download_info:
            page.click("#pdf-btn")
        download = download_info.value
        pdf_path = Path(self.data_dir.name) / "download" / download.suggested_filename
        pdf_path.parent.mkdir(parents=True, exist_ok=True)
        download.save_as(str(pdf_path))
        self.assertTrue(download.suggested_filename.endswith(".pdf"), download.suggested_filename)
        head = pdf_path.read_bytes()[:5]
        self.assertEqual(b"%PDF-", head, "下载内容不是 PDF")
        self.assertGreater(pdf_path.stat().st_size, 1_000, "PDF 过小，疑似失败")
        page.wait_for_function(
            "() => document.getElementById('pdf-result').textContent.includes('已导出')",
            timeout=30_000,
        )
        self.assertIn("页", page.inner_text("#pdf-result"))

        # 8) 轻视频模拟面试（FEAT-ITV-02）：切换视频模式 → 创建 → 逐题作答 → completed → 复盘报告
        page.goto(f"{self.base_url}/interview.html")
        page.wait_for_selector("#nav-user .nav-name", timeout=20_000)
        page.click("#mode-video")
        page.wait_for_selector("#video-stage:not([hidden])", timeout=10_000)
        self.assertIn("active", page.get_attribute("#mode-video", "class") or "")
        self.assertIn("轻视频", page.inner_text("#interview-mode"))
        page.fill("#resume-id", resume_id)
        page.click("#start-btn")
        page.wait_for_function(
            "() => document.getElementById('interview-state').textContent.trim() !== '未开始'",
            timeout=30_000,
        )
        self.assertIn("轻视频", page.inner_text("#interview-mode"))
        answers = self._answer_until_completed()

        self.assertIn("已完成", page.inner_text("#interview-state"))
        self.assertIn("面试已结束", page.inner_text("#next-question"))
        self.assertGreaterEqual(len(page.locator("#question-list li").all()), 6)
        self.assertGreaterEqual(len(page.locator("#answer-list li").all()), 6)
        page.wait_for_selector("#report-card:not([hidden])", timeout=10_000)
        self.assertEqual(len(page.locator("#report-kpis .kpi-box").all()), 4)
        self.assertGreater(len(page.locator("#report-reviews .review-item").all()), 0)
        self.assertIn("需人工核对", page.inner_text("#report-disclaimer"))
        shot_interview = self._shot(SHOT_INTERVIEW)

        # 9) Q5 三事件核对：**直接读临时目录下落盘的 usage_events.json**（不经过接口响应）
        user_id = page.evaluate(
            """async () => {
                const token = sessionStorage.getItem('career_token') || '';
                const resp = await fetch('/api/v1/auth/me', {
                    headers: token ? {Authorization: 'Bearer ' + token} : {}
                });
                const payload = await resp.json();
                return (payload.data && payload.data.user && payload.data.user.user_id) || '';
            }"""
        )
        self.assertTrue(user_id.startswith("usr_"), f"未拿到 user_id：{user_id!r}")

        rows = UsageEventStore(self.test_settings).events()
        mine = [e for e in rows if e.get("user_id") == user_id]
        types = [e["event_type"] for e in mine]
        self.assertEqual(
            set(Q5_EVENT_TYPES),
            set(types),
            f"Q5 三事件不齐全：实际 {types}（该用户 {len(mine)} 条 / 全库 {len(rows)} 条）",
        )
        self.assertEqual(len(Q5_EVENT_TYPES), len(types), f"三事件应各一条：{types}")
        for event in mine:
            self.assertEqual(
                {"event_id", "event_type", "user_id", "created_at", "result"},
                set(event),
                f"事件字段不是 5 列白名单：{sorted(event)}",
            )

        # 10) 用项目自带取证脚本再核一遍（退出码 0 = 该用户三事件齐全）
        verify_env = os.environ.copy()
        verify_env.update(
            {
                "MYSQL_HOST": self.test_settings.mysql_host,
                "MYSQL_PORT": str(self.test_settings.mysql_port),
                "MYSQL_USER": self.test_settings.mysql_user,
                "MYSQL_PASSWORD": self.test_settings.mysql_password,
                "MYSQL_DATABASE": self.test_settings.mysql_database,
            }
        )
        verify = subprocess.run(
            [sys.executable, str(VERIFY_SCRIPT), "--database", self.test_settings.mysql_database],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=60,
            cwd=str(ROOT),
            env=verify_env,
        )
        self.assertEqual(0, verify.returncode, f"verify_q5_evidence 退出码非 0：{verify.stdout}{verify.stderr}")

        # 11) 断网兜底回归（CODE-REVIEW-01 批次 1 #4）：
        #     浏览器置为离线后，重新调用 initNav(true)，必须保留令牌、留在原页面。
        context.set_offline(True)
        offline = page.evaluate(
            """async () => {
                const before = sessionStorage.getItem('career_token') || '';
                const res = await window.CareerAPI.get('/api/v1/auth/me');
                window.CareerAuth.initNav(true);
                await new Promise(function (resolve) { setTimeout(resolve, 250); });
                return {
                    code: res.code,
                    status: res.status,
                    ok: res.ok,
                    tokenBefore: before.length,
                    tokenAfter: (sessionStorage.getItem('career_token') || '').length,
                    path: location.pathname,
                    banner: (document.getElementById('net-banner') || {}).textContent || ''
                };
            }"""
        )
        self.assertFalse(offline["ok"], f"离线时不应返回成功：{offline}")
        self.assertIn(
            offline["code"], ("E_OFFLINE", "E_NETWORK", "E_TIMEOUT"),
            f"离线应判为网络类错误，而不是 401：{offline}",
        )
        self.assertGreater(offline["tokenBefore"], 0, "离线前应有登录令牌")
        self.assertEqual(
            offline["tokenBefore"], offline["tokenAfter"],
            "网络错误时令牌被清除（会被踢回登录页）",
        )
        self.assertEqual("/interview.html", offline["path"], "网络错误时不应跳转")
        self.assertIn("登录态", offline["banner"], f"未出现可恢复提示：{offline}")
        page.wait_for_timeout(300)
        self.assertIn("/interview.html", page.url, "离线后被跳回登录页")

        # 恢复网络后，一次成功请求应自动收起顶部提示条
        context.set_offline(False)
        page.evaluate("async () => { await window.CareerAPI.get('/api/v1/auth/me'); }")
        recovered = page.evaluate(
            "() => ({ banner: !!document.getElementById('net-banner'), url: location.pathname })"
        )
        self.assertFalse(recovered["banner"], "恢复网络后提示条未收起")
        self.assertEqual("/interview.html", recovered["url"])

        # 12) 报告数据（stdout 供人工核对）
        print(
            "E2E-01: " + json.dumps(
                {
                    "base_url": self.base_url,
                    "account": E2E_ACCOUNT,
                    "user_id": user_id,
                    "resume_id": resume_id,
                    "answers": answers,
                    "interview_state": page.inner_text("#interview-state"),
                    "q5_event_types": types,
                    "usage_events_total": len(rows),
                    "pdf_bytes": pdf_path.stat().st_size,
                    "verify_exit": verify.returncode,
                    "offline_code": offline["code"],
                    "offline_token_kept": offline["tokenBefore"] == offline["tokenAfter"],
                    "offline_url_kept": recovered["url"] == "/interview.html",
                    "screenshots": [shot_login, shot_resume, shot_interview],
                },
                ensure_ascii=False,
            ),
            flush=True,
        )

        # 13) FEATURE-GAP-01 ②：技能差距 + 4 周路线图（复用学生令牌，无新账号）
        page.goto(f"{self.base_url}/skills.html")
        page.wait_for_selector("#nav-user .nav-name", timeout=20_000)
        page.evaluate(
            """async () => {
                await window.CareerAPI.put('/api/v1/profile/skills', {
                    skills: [
                        {skill_name: 'Python', level: 3, source: 'self_assessment'},
                        {skill_name: 'FastAPI', level: 3, source: 'self_assessment'}
                    ],
                    export_authorized: true
                });
            }"""
        )
        page.fill(
            "#jd_text",
            "岗位要求熟悉 Python、FastAPI、SQL、Docker 与 Linux，"
            "参与大模型应用开发与 API 接口设计，能阅读英文文档并完成联调。",
        )
        page.click("#submit-btn")
        page.wait_for_function(
            "() => document.querySelectorAll('#gap-roadmap li').length === 4",
            timeout=30_000,
        )
        self.assertIn("规则生成 / 需人工核对", page.inner_text("#gap-card"))
        self.assertGreater(len(page.locator("#gap-matched li").all()), 0)
        self.assertGreater(len(page.locator("#gap-missing li").all()), 0)
        shot_gap = self._shot(SHOT_GAP)

        # 14) FEATURE-GAP-01 ①：切换教师账号，验证推荐看板仅教师可见且能查出候选人
        teacher = page.evaluate(
            """async (inviteCode) => {
                const API = window.CareerAPI;
                const account = 'e2e_teacher_01';
                await API.post('/api/v1/auth/register', {
                    account: account, password: 'E2ePass2026',
                    display_name: 'E2E 教师', role: 'teacher',
                    invite_code: inviteCode
                }, {auth: false});
                const login = await API.post('/api/v1/auth/login', {
                    account: account, password: 'E2ePass2026'
                }, {auth: false});
                if (!login.ok) { return {ok: false, code: login.code}; }
                API.setToken(login.data.access_token);
                const job = await API.post('/api/v1/jobs', {
                    company_name: 'E2E 演示企业',
                    position_name: 'AI 应用实习生',
                    jd_text: '岗位要求熟悉 Python、FastAPI、SQL 与 Docker，'
                             + '参与大模型应用开发与接口联调，需具备文档能力。'
                });
                return {
                    ok: job.ok,
                    job_id: job.ok ? job.data.job.job_id : '',
                    code: job.code
                };
            }""",
            self.teacher_invite_code,
        )
        self.assertTrue(teacher.get("ok"), f"教师演示岗位创建失败：{teacher}")
        page.goto(f"{self.base_url}/me.html")
        page.wait_for_selector("#teacher-board:not([hidden])", timeout=20_000)
        page.wait_for_function(
            "() => document.querySelectorAll('#board-job option').length > 0",
            timeout=20_000,
        )
        page.click("#board-query")
        page.wait_for_function(
            "() => document.querySelectorAll('#board-list li').length > 0",
            timeout=30_000,
        )
        # UI-PROD-01 C：技术字段已改为用户语言，锚点改为「匹配依据」
        self.assertIn("匹配依据", page.inner_text("#board-algo"))
        self.assertIn("规则生成 / 需人工核对", page.inner_text("#teacher-board"))
        self.assertGreater(len(page.locator("#board-list li .gap-pill").all()), 0)
        # 可选能力：定制简历预览（服务端模板 HTML 渲染进 iframe srcdoc）
        page.click("#board-preview")
        page.wait_for_function(
            """() => {
                const f = document.getElementById('board-frame');
                return f && !f.hasAttribute('hidden') && typeof f.srcdoc === 'string'
                    && f.srcdoc.length > 500;
            }""",
            timeout=30_000,
        )
        preview_msg = page.inner_text("#board-preview-msg")
        self.assertIn("规则生成 / 需人工核对", preview_msg)
        # UI-PROD-01 C：模板标识已改为用户语言，锚点改为「A4 单页」
        self.assertIn("A4 单页", preview_msg)
        shot_board = self._shot(SHOT_BOARD)

        print(
            "E2E-01 feature cards: " + json.dumps(
                {
                    "gap_roadmap_weeks": 4,
                    "teacher_job_id": teacher.get("job_id", ""),
                    "board_candidates": len(page.locator("#board-list li").all()),
                    "screenshots": [shot_gap, shot_board],
                },
                ensure_ascii=False,
            ),
            flush=True,
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
