"""FEAT-IMPORT-JOBS-01：PDF / Word (.docx) 简历文本提取与岗位库外链入口测试。"""
from __future__ import annotations

import asyncio
import io
import secrets
import sys
import unittest
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx

from app.main import create_app
from app.services.resume_extract import extract_resume_text
from app.core.errors import ApiError
from tests.db_test_helper import make_test_settings


def _make_minimal_docx(paragraphs: list[str], table_rows: list[list[str]] | None = None) -> bytes:
    w = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    p_xml = "".join(
        f"<w:p><w:r><w:t>{text}</w:t></w:r></w:p>" for text in paragraphs
    )
    tbl_xml = ""
    if table_rows:
        rows = "".join(
            "<w:tr>"
            + "".join(
                f"<w:tc><w:p><w:r><w:t>{cell}</w:t></w:r></w:p></w:tc>"
                for cell in row
            )
            + "</w:tr>"
            for row in table_rows
        )
        tbl_xml = f"<w:tbl>{rows}</w:tbl>"
    doc_xml = (
        f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<w:document xmlns:w="{w}"><w:body>{p_xml}{tbl_xml}</w:body></w:document>'
    )
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("word/document.xml", doc_xml.encode("utf-8"))
    return buf.getvalue()


def _make_minimal_pdf(ascii_line: str) -> bytes:
    """构造最小合法单页 PDF（含一行可提取文本，供 pypdf 单元测试）。"""
    safe = ascii_line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    stream = f"BT /F1 12 Tf 50 750 Td ({safe}) Tj ET\n".encode("latin-1")
    objs = [
        b"1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj\n",
        b"2 0 obj << /Type /Pages /Kids [3 0 R] /Count 1 >> endobj\n",
        b"3 0 obj << /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >> endobj\n",
        b"4 0 obj << /Length " + str(len(stream)).encode("ascii") + b" >> stream\n" + stream + b"endstream endobj\n",
        b"5 0 obj << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> endobj\n",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for obj in objs:
        offsets.append(len(out))
        out.extend(obj)
    xref_pos = len(out)
    out.extend(f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode("ascii"))
    for off in offsets[1:]:
        out.extend(f"{off:010d} 00000 n \n".encode("ascii"))
    out.extend(
        f"trailer << /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode("ascii")
    )
    return bytes(out)


class ResumeExtractAndJobLinksTests(unittest.TestCase):
    def setUp(self) -> None:
        self.settings = make_test_settings()
        self.app = create_app(self.settings)

    def _client(self):
        return httpx.AsyncClient(
            transport=httpx.ASGITransport(app=self.app),
            base_url="http://testserver",
        )

    def test_01_extract_docx_and_pdf_unit(self) -> None:
        docx_bytes = _make_minimal_docx(
            ["张三 | 13800000000 | zhangsan@example.com"],
            table_rows=[["专业技能", "Python、FastAPI、MySQL"]],
        )
        res_docx = extract_resume_text("resume.docx", docx_bytes)
        self.assertEqual(res_docx["file_type"], "docx")
        self.assertIn("张三", res_docx["text"])
        self.assertIn("FastAPI", res_docx["text"])

        pdf_bytes = _make_minimal_pdf("ZhangSan Python FastAPI Engineer")
        res_pdf = extract_resume_text("resume.pdf", pdf_bytes)
        self.assertEqual(res_pdf["file_type"], "pdf")
        self.assertIn("FastAPI", res_pdf["text"])

        with self.assertRaises(ApiError) as ctx:
            extract_resume_text("old.doc", b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 16)
        self.assertEqual(ctx.exception.http_status, 422)

    def test_02_http_extract_endpoint_and_jobs_platform_links(self) -> None:
        async def scenario():
            async with self._client() as client:
                # 未登录 → 401
                anon = await client.post(
                    "/api/v1/resumes/extract-text",
                    files={"file": ("a.pdf", _make_minimal_pdf("Hello"), "application/pdf")},
                )
                self.assertEqual(anon.status_code, 401)

                # 注册登录学生账号
                account = "ext" + secrets.token_hex(4)
                await client.post(
                    "/api/v1/auth/register",
                    json={
                        "account": account,
                        "password": "Test2026pass",
                        "display_name": "解析测试",
                        "role": "student",
                    },
                )
                login = await client.post(
                    "/api/v1/auth/login",
                    json={"account": account, "password": "Test2026pass"},
                )
                headers = {"Authorization": "Bearer " + login.json()["data"]["access_token"]}

                # 上传 .docx
                docx_resp = await client.post(
                    "/api/v1/resumes/extract-text",
                    headers=headers,
                    files={
                        "file": (
                            "my_resume.docx",
                            _make_minimal_docx(["李四 | AI 实习生", "技能：Python、SQL"]),
                            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                        )
                    },
                )
                self.assertEqual(docx_resp.status_code, 200, docx_resp.text)
                self.assertIn("李四", docx_resp.json()["data"]["text"])

                # 上传 .pdf
                pdf_resp = await client.post(
                    "/api/v1/resumes/extract-text",
                    headers=headers,
                    files={
                        "file": (
                            "my_resume.pdf",
                            _make_minimal_pdf("LiSi AI Intern Python"),
                            "application/pdf",
                        )
                    },
                )
                self.assertEqual(pdf_resp.status_code, 200, pdf_resp.text)
                self.assertIn("Python", pdf_resp.json()["data"]["text"])

                # 检查 jobs.html 招聘平台直达卡片与 resume.html accept 属性
                jobs_page = await client.get("/jobs.html")
                self.assertEqual(jobs_page.status_code, 200)
                for marker in ('id="job-platforms"', "nowcoder.com", "zhipin.com", "shixiseng.com", "ncss.cn"):
                    self.assertIn(marker, jobs_page.text)

                resume_page = await client.get("/resume.html")
                self.assertEqual(resume_page.status_code, 200)
                self.assertIn('accept=".pdf,.docx,.txt,.md,.json"', resume_page.text)

        asyncio.run(scenario())


if __name__ == "__main__":
    unittest.main(verbosity=2)
