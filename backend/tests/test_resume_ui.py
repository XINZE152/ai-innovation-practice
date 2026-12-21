"""RESUME-UI-01：魔方风格结构化简历字段与模板测试（2026-12-21）。

覆盖：结构化字段写入/渲染、照片白名单与大小门禁、旧记录兼容降级、
主题色生效与 PDF 仍单页。全部使用临时目录（TempDataMixin），不写 backend/.data/。
"""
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
    render_resume_handler,
)
from app.core.errors import ErrorCode
from app.services.runtime import build_runtime
from app.services.resume_service import PHOTO_MAX_BYTES
from tests.helpers import TempDataMixin

BASE = {
    "title": "张新洋 - AI 应用开发实习生",
    "summary": "人工智能专业应届生，熟悉 FastAPI 与大模型应用落地。",
    "skills": ["Python", "FastAPI"],
    "projects": [{"title": "职业发展平台", "description": "负责后端接口。", "period": "2026/03-2026/06"}],
    "education": "中国计量大学 人工智能 本科",
}

STRUCTURED = dict(
    BASE,
    name="张新洋", phone="13800000000", email="zhang@example.com",
    github="https://github.com/XINZE152", theme="teal",
    education_items=[{
        "school": "中国计量大学", "degree": "本科", "major": "人工智能",
        "period": "2023/09-至今", "description": "主干课程：Python程序设计、机器学习。",
    }],
    internships=[{
        "company": "杭州云栖智能科技", "role": "后端开发实习生",
        "period": "2026/03-2026/06", "description": "参与接口开发与单元测试。",
    }],
    self_review="学习能力强，具备良好的文档习惯。",
)


class ResumeUiTests(TempDataMixin, unittest.TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.runtime = build_runtime(self.settings())

    def _principal(self):
        account = "u" + secrets.token_hex(4)
        dispatch(register_handler,
                 {"account": account, "password": "Test2024pass",
                  "display_name": "简历UI测试", "role": "student"},
                 self.runtime.auth)
        _, body = dispatch(login_handler,
                           {"account": account, "password": "Test2024pass"},
                           self.runtime.auth)
        return self.runtime.tokens.verify(body["data"]["access_token"])

    def _create(self, payload, principal):
        status, body = dispatch(create_resume_handler, payload, principal,
                                self.runtime.resumes)
        self.assertEqual(status, 201, body.get("message"))
        return body["data"]["resume"]["resume_id"]

    def test_01_structured_fields_roundtrip_and_render(self) -> None:
        principal = self._principal()
        rid = self._create(STRUCTURED, principal)
        _, body = dispatch(get_resume_handler, rid, principal, self.runtime.resumes)
        resume = body["data"]["resume"]
        self.assertEqual(resume["name"], "张新洋")
        self.assertEqual(resume["theme"], "teal")
        self.assertEqual(resume["education_items"][0]["school"], "中国计量大学")
        self.assertEqual(resume["internships"][0]["company"], "杭州云栖智能科技")
        _, rendered = dispatch(render_resume_handler, rid, principal,
                               self.runtime.resumes)
        html_text = rendered["data"]["html"]
        self.assertIn("@page", html_text)
        self.assertIn("size: A4", html_text)
        self.assertIn("张新洋", html_text)
        self.assertIn("教育经历", html_text)
        self.assertIn("实习经历", html_text)
        self.assertIn("自我评价", html_text)
        self.assertIn("#0d9488", html_text)  # teal 主题色
        self.assertEqual(rendered["data"]["template"], "fixed_a4_single_page_v1")

    def test_02_photo_whitelist_and_size_gate(self) -> None:
        principal = self._principal()
        png = b"\x89PNG\r\n\x1a\n" + b"x" * 64
        good = "data:image/png;base64," + base64.b64encode(png).decode("ascii")
        rid = self._create(dict(STRUCTURED, photo=good), principal)
        _, body = dispatch(get_resume_handler, rid, principal, self.runtime.resumes)
        self.assertEqual(body["data"]["resume"]["photo"], good)

        bad_mime = "data:image/svg+xml;base64," + base64.b64encode(png).decode("ascii")
        status, body = dispatch(create_resume_handler, dict(STRUCTURED, photo=bad_mime),
                                principal, self.runtime.resumes)
        self.assertEqual(status, 422)
        self.assertEqual(body["code"], ErrorCode.INVALID_PARAM.value)

        huge = b"\x89PNG\r\n\x1a\n" + b"x" * (PHOTO_MAX_BYTES + 1)
        over = "data:image/png;base64," + base64.b64encode(huge).decode("ascii")
        status, body = dispatch(create_resume_handler, dict(STRUCTURED, photo=over),
                                principal, self.runtime.resumes)
        self.assertEqual(status, 422)

    def test_03_old_record_falls_back_without_migration(self) -> None:
        principal = self._principal()
        rid = self._create(BASE, principal)
        _, body = dispatch(get_resume_handler, rid, principal, self.runtime.resumes)
        resume = body["data"]["resume"]
        self.assertEqual(resume["name"], "")
        self.assertEqual(resume["theme"], "blue")
        self.assertEqual(resume["education_items"], [])
        _, rendered = dispatch(render_resume_handler, rid, principal,
                               self.runtime.resumes)
        self.assertIn("中国计量大学 人工智能 本科", rendered["data"]["html"])

    def test_04_real_pdf_single_page_with_structured_fields(self) -> None:
        principal = self._principal()
        rid = self._create(STRUCTURED, principal)
        status, body = dispatch(export_pdf_handler, rid, principal,
                                self.runtime.resumes)
        self.assertEqual(status, 200, body.get("message"))
        self.assertEqual(body["data"]["pdf_pages"], 1)
        self.assertTrue(base64.b64decode(body["data"]["content_base64"]).startswith(b"%PDF"))
        print("resume_ui_pdf_pages=", body["data"]["pdf_pages"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
