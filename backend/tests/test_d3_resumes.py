"""二/5 AI 简历测试（D3-01）：正常、边界、异常、未登录四类 + PDF 真实导出。"""
from __future__ import annotations

import base64
import secrets
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.api.auth import dispatch, login_handler, register_handler
from app.api.resumes import (
    create_resume_handler, export_pdf_handler, get_resume_handler,
    render_resume_handler, update_resume_handler,
)
from app.core.errors import ErrorCode
from app.services.runtime import build_runtime
from tests.helpers import TempDataMixin

VALID = {
    "title": "张三 - AI 算法实习生",
    "summary": "熟悉 Python 与大模型应用开发，参与过课程级 RAG 项目，具备数据处理与团队协作经验。",
    "skills": ["Python", "PyTorch", "RAG", "SQL"],
    "projects": [
        {"title": "AI 面试系统", "description": "负责后端接口与模型接入。"},
    ],
    "education": "中国计量大学 人工智能专业",
}


class D3ResumeTests(TempDataMixin, unittest.TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.runtime = build_runtime(self.settings())

    def _principal(self):
        account = "u" + secrets.token_hex(4)
        dispatch(
            register_handler,
            {"account": account, "password": "Test2024pass",
             "display_name": "简历测试", "role": "student"},
            self.runtime.auth,
        )
        _, body = dispatch(
            login_handler,
            {"account": account, "password": "Test2024pass"},
            self.runtime.auth,
        )
        return self.runtime.tokens.verify(body["data"]["access_token"])

    def _create(self, principal=None):
        principal = principal or self._principal()
        status, body = dispatch(
            create_resume_handler, VALID, principal, self.runtime.resumes
        )
        self.assertEqual(status, 201)
        return principal, body["data"]["resume"]["resume_id"]

    # 正常：创建 / 查询 / 编辑 / 模板渲染
    def test_01_create_get_update_render(self) -> None:
        principal, resume_id = self._create()
        status, body = dispatch(
            get_resume_handler, resume_id, principal, self.runtime.resumes
        )
        self.assertEqual(status, 200)
        self.assertEqual(body["data"]["resume"]["title"], VALID["title"])
        self.assertLessEqual(body["data"]["estimated_pages"], 1.5)

        status, body = dispatch(
            update_resume_handler, resume_id,
            dict(VALID, title="张三 - 更新版"), principal, self.runtime.resumes,
        )
        self.assertEqual(status, 200)
        self.assertEqual(body["data"]["resume"]["title"], "张三 - 更新版")

        status, body = dispatch(
            render_resume_handler, resume_id, principal, self.runtime.resumes
        )
        self.assertEqual(status, 200)
        self.assertIn("@page", body["data"]["html"])
        self.assertIn("size: A4", body["data"]["html"])
        self.assertEqual(body["data"]["template"], "fixed_a4_single_page_v1")

    # 边界：空列表、HTML 转义、页数上限
    def test_02_boundary_empty_lists_escape_and_page_limit(self) -> None:
        principal = self._principal()
        payload = dict(VALID, skills=[], projects=[], title="<script>x</script>")
        status, body = dispatch(
            create_resume_handler, payload, principal, self.runtime.resumes
        )
        self.assertEqual(status, 201)
        resume_id = body["data"]["resume"]["resume_id"]
        _, rendered = dispatch(
            render_resume_handler, resume_id, principal, self.runtime.resumes
        )
        self.assertNotIn("<script>", rendered["data"]["html"])
        self.assertIn("&lt;script&gt;", rendered["data"]["html"])

        too_long = dict(
            VALID,
            summary="熟悉大模型应用与数据处理。" * 60,
            projects=[{"title": f"项目{i}", "description": "负责模型接入与效果验证与线上稳定性优化。" * 80}
                      for i in range(8)],
        )
        status, body = dispatch(
            create_resume_handler, too_long, principal, self.runtime.resumes
        )
        self.assertEqual(status, 422)
        self.assertEqual(body["code"], ErrorCode.RESUME_TOO_LONG.value)

    # 异常：参数 / 不存在 / 他人
    def test_03_invalid_not_found_forbidden(self) -> None:
        principal, resume_id = self._create()
        for payload in (
            dict(VALID, title=""),
            dict(VALID, summary=""),
            dict(VALID, skills=["A", "a"]),
            dict(VALID, skills=[f"S{i}" for i in range(31)]),
            dict(VALID, projects=[{"title": ""}]),
            {},
        ):
            status, body = dispatch(
                create_resume_handler, payload, principal, self.runtime.resumes
            )
            self.assertEqual(status, 422, str(payload)[:50])
        status, body = dispatch(
            get_resume_handler, "res_0000000000000000", principal,
            self.runtime.resumes,
        )
        self.assertEqual(status, 404)
        other = self._principal()
        status, body = dispatch(
            get_resume_handler, resume_id, other, self.runtime.resumes
        )
        self.assertEqual(status, 403)

    # 未登录
    def test_04_unauthenticated(self) -> None:
        status, body = dispatch(
            create_resume_handler, VALID, None, self.runtime.resumes
        )
        self.assertEqual(status, 401)
        self.assertEqual(body["code"], ErrorCode.UNAUTHORIZED.value)

    # PDF 真实导出与页数实测（Playwright + Chromium）
    def test_05_real_pdf_export_and_page_measurement(self) -> None:
        principal, resume_id = self._create()
        status, body = dispatch(
            export_pdf_handler, resume_id, principal, self.runtime.resumes
        )
        self.assertEqual(status, 200, body.get("message"))
        data = body["data"]
        self.assertEqual(data["engine"], "playwright")
        self.assertEqual(data["pdf_pages"], 1)
        self.assertLessEqual(data["pdf_pages"], data["page_limit"])
        pdf = base64.b64decode(data["content_base64"])
        self.assertTrue(pdf.startswith(b"%PDF"))
        self.assertEqual(len(pdf), data["bytes"])
        print("pdf_real_pages=", data["pdf_pages"], "pdf_bytes=", data["bytes"])

    # 持久化重启
    def test_06_persists_across_restart(self) -> None:
        principal, resume_id = self._create()
        restarted = build_runtime(self.runtime.settings)
        _, body = dispatch(
            get_resume_handler, resume_id, principal, restarted.resumes
        )
        self.assertEqual(body["data"]["resume"]["resume_id"], resume_id)


if __name__ == "__main__":
    unittest.main(verbosity=2)
