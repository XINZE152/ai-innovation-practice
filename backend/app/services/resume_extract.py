"""已有简历文件（PDF / Word .docx / 纯文本）纯内存文本提取（FEAT-IMPORT-JOBS-01）。

安全约束（对齐 PROJECT_RULES.md 3.1 / 3.2）：
- 仅在内存中解析上传字节，**绝不落盘、绝不记录简历正文日志**；
- 强制 5MB 文件大小上限、扩展名白名单与魔数校验；
- `.docx` 使用标准库 `zipfile` + `xml.etree.ElementTree` 提取段落与表格文本（禁用外部实体，防 XXE）；
- `.pdf` 使用 `pypdf` 逐页提取文本；若为扫描图片版 PDF（无可选文字）给出明确可读提示。
"""
from __future__ import annotations

import io
from pathlib import Path
import re
from typing import Any, Dict, List
import xml.etree.ElementTree as ET
import zipfile

from app.core.errors import ApiError, ErrorCode

MAX_UPLOAD_BYTES = 5 * 1024 * 1024  # 5 MB
MAX_EXTRACTED_CHARS = 30_000
_PDF_MAGIC = b"%PDF-"
_ZIP_MAGIC = b"PK\x03\x04"
_DOC_LEGACY_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
_W_NS = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def _extract_pdf_text(raw: bytes) -> str:
    if not raw.startswith(_PDF_MAGIC):
        raise ApiError(ErrorCode.INVALID_PARAM, "文件内容不是有效的 PDF 格式", 422)
    try:
        from pypdf import PdfReader
    except ImportError as exc:
        raise ApiError(
            ErrorCode.INTERNAL_ERROR,
            "服务端尚未安装 PDF 解析依赖（pypdf）",
            500,
        ) from exc
    try:
        reader = PdfReader(io.BytesIO(raw))
        pages: List[str] = []
        for page in reader.pages[:20]:
            text = ""
            try:
                # 使用 layout 模式按视觉从上到下顺序提取，避免带边框的章节标题被排到页尾
                raw_layout = page.extract_text(extraction_mode="layout") or ""
                cleaned_lines = [
                    re.sub(r"[ \t]{2,}", " ", ln).strip()
                    for ln in raw_layout.splitlines()
                ]
                text = "\n".join(ln for ln in cleaned_lines if ln).strip()
            except Exception:  # noqa: BLE001
                text = ""
            if not text:
                text = (page.extract_text() or "").strip()
            if text:
                pages.append(text)
    except Exception as exc:  # noqa: BLE001
        raise ApiError(
            ErrorCode.INVALID_PARAM,
            "PDF 文件解析失败，请确认文件未加密且未损坏",
            422,
        ) from exc
    merged = "\n\n".join(pages).strip()
    if not merged:
        raise ApiError(
            ErrorCode.INVALID_PARAM,
            "未能从该 PDF 中提取到文字（可能是扫描图片版 PDF），请先转文字或直接复制粘贴内容",
            422,
        )
    return merged


def _extract_docx_text(raw: bytes) -> str:
    if not raw.startswith(_ZIP_MAGIC):
        raise ApiError(ErrorCode.INVALID_PARAM, "文件内容不是有效的 Word (.docx) 格式", 422)
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as zf:
            if "word/document.xml" not in zf.namelist():
                raise ApiError(
                    ErrorCode.INVALID_PARAM,
                    "Word 文件缺少正文结构（word/document.xml）",
                    422,
                )
            info = zf.getinfo("word/document.xml")
            if info.file_size > 20 * 1024 * 1024:
                raise ApiError(ErrorCode.INVALID_PARAM, "Word 文档内容过大", 422)
            xml_bytes = zf.read("word/document.xml")
    except ApiError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise ApiError(
            ErrorCode.INVALID_PARAM,
            "Word (.docx) 文件损坏或无法读取",
            422,
        ) from exc

    try:
        root = ET.fromstring(xml_bytes)
    except ET.ParseError as exc:
        raise ApiError(ErrorCode.INVALID_PARAM, "Word 文档 XML 解析失败", 422) from exc

    lines: List[str] = []
    body = root.find(f"{_W_NS}body")
    container = body if body is not None else root
    for child in container:
        if child.tag == f"{_W_NS}p":
            para = "".join(t.text or "" for t in child.iter(f"{_W_NS}t")).strip()
            if para:
                lines.append(para)
        elif child.tag == f"{_W_NS}tbl":
            for tr in child.findall(f".//{_W_NS}tr"):
                cells = []
                for tc in tr.findall(f"{_W_NS}tc"):
                    cell_text = " ".join(
                        "".join(t.text or "" for t in p.iter(f"{_W_NS}t")).strip()
                        for p in tc.findall(f".//{_W_NS}p")
                    ).strip()
                    if cell_text:
                        cells.append(cell_text)
                if cells:
                    lines.append(" | ".join(cells))

    merged = "\n".join(lines).strip()
    if not merged:
        raise ApiError(
            ErrorCode.INVALID_PARAM,
            "未能从该 Word 文档中提取到正文内容",
            422,
        )
    return merged


def _extract_plain_text(raw: bytes) -> str:
    for enc in ("utf-8-sig", "utf-8", "gb18030"):
        try:
            text = raw.decode(enc).strip()
            if text:
                return text
        except UnicodeDecodeError:
            continue
    raise ApiError(ErrorCode.INVALID_PARAM, "文本文件编码无法识别（请使用 UTF-8）", 422)


def extract_resume_text(filename: str, raw: bytes) -> Dict[str, Any]:
    """根据扩展名与魔数在内存中提取简历纯文本，返回 {filename, file_type, text, char_count}。"""
    clean_name = Path(str(filename or "resume")).name[:120]
    ext = Path(clean_name).suffix.lower()

    if not raw:
        raise ApiError(ErrorCode.INVALID_PARAM, "上传文件为空", 422)
    if len(raw) > MAX_UPLOAD_BYTES:
        raise ApiError(
            ErrorCode.INVALID_PARAM,
            f"简历文件过大（上限 {MAX_UPLOAD_BYTES // (1024 * 1024)}MB）",
            422,
        )

    if ext == ".doc" or raw.startswith(_DOC_LEGACY_MAGIC):
        raise ApiError(
            ErrorCode.INVALID_PARAM,
            "暂不支持旧版 .doc 二进制格式，请在 Word 或 WPS 中另存为 .docx 或 .pdf 后上传",
            422,
        )

    if ext == ".pdf":
        text = _extract_pdf_text(raw)
        file_type = "pdf"
    elif ext == ".docx":
        text = _extract_docx_text(raw)
        file_type = "docx"
    elif ext in (".txt", ".md", ".json"):
        text = _extract_plain_text(raw)
        file_type = ext.lstrip(".")
    else:
        raise ApiError(
            ErrorCode.INVALID_PARAM,
            "仅支持 .pdf、.docx、.txt、.md、.json 格式的简历文件",
            422,
        )

    truncated = False
    if len(text) > MAX_EXTRACTED_CHARS:
        text = text[:MAX_EXTRACTED_CHARS]
        truncated = True

    return {
        "filename": clean_name,
        "file_type": file_type,
        "text": text,
        "char_count": len(text),
        "truncated": truncated,
    }
