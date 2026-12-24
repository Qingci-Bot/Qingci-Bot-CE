# Copyright (C) 2026 Zhou Zhe (aka luoqingci)
# SPDX-License-Identifier: GPL-3.0-or-later
# Additional terms under GPLv3 Section 7: see NOTICE

"""RAG 多格式文档解析器测试（txt/md/html/csv/json/docx/pdf 与安全边界）"""

from __future__ import annotations

import builtins
import io
import zipfile

import pytest

from bot.rag.extractors import (
    MAX_DOCX_XML_BYTES,
    extract_text_from_bytes,
    is_pdf_available,
    is_supported_upload,
    sanitize_doc_name,
)


def _make_docx_bytes(xml_body: str) -> bytes:
    doc_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        f"<w:body>{xml_body}</w:body></w:document>"
    )
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("word/document.xml", doc_xml.encode("utf-8"))
    return buf.getvalue()


def _make_minimal_pdf_bytes(text: str) -> bytes:
    """构造含单页可见 ASCII 文本的最小合法 PDF 字节流"""
    escaped = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    content = f"BT /F1 12 Tf 72 720 Td ({escaped}) Tj ET\n".encode("ascii")
    objects = [
        b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n",
        b"2 0 obj\n<< /Type /Pages /Kids [3 0 R] /Count 1 >>\nendobj\n",
        b"3 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
        b"/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>\nendobj\n",
        b"4 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>\nendobj\n",
        f"5 0 obj\n<< /Length {len(content)} >>\nstream\n".encode("ascii")
        + content
        + b"endstream\nendobj\n",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for obj in objects:
        offsets.append(len(out))
        out.extend(obj)
    xref_pos = len(out)
    out.extend(f"xref\n0 {len(objects) + 1}\n".encode("ascii"))
    out.extend(b"0000000000 65535 f \n")
    for off in offsets[1:]:
        out.extend(f"{off:010d} 00000 n \n".encode("ascii"))
    out.extend(
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode(
            "ascii"
        )
    )
    return bytes(out)


def test_supported_upload_and_sanitize_doc_name():
    assert is_supported_upload("guide.pdf") is True
    assert is_supported_upload("notes.MARKDOWN") is True
    assert is_supported_upload("shell.exe") is False

    assert sanitize_doc_name("path/to/产品 手册 v1.docx") == "产品_手册_v1"
    assert sanitize_doc_name("..\\..\\evil name!.md") == "evil_name"
    assert sanitize_doc_name("///") == "document"
    assert len(sanitize_doc_name("a" * 100 + ".txt")) == 64


def test_extract_txt_utf8_gbk_and_markdown():
    text, fmt = extract_text_from_bytes("note.txt", "你好，世界".encode())
    assert fmt == "text"
    assert text == "你好，世界"

    text_gbk, fmt_gbk = extract_text_from_bytes("legacy.txt", "中文GBK文本".encode("gb18030"))
    assert fmt_gbk == "text"
    assert text_gbk == "中文GBK文本"

    text_md, fmt_md = extract_text_from_bytes("readme.markdown", b"# Title\n\nBody")
    assert fmt_md == "markdown"
    assert "# Title" in text_md


def test_extract_html_strips_scripts_and_styles():
    html = (
        "<html><head><title>Hidden</title><style>.x{color:red}</style></head>"
        "<body><h1>知识标题</h1><script>alert(1)</script><p>第一段内容。</p>"
        "<div>第二段内容</div></body></html>"
    ).encode()
    text, fmt = extract_text_from_bytes("page.html", html)
    assert fmt == "html"
    assert "alert(1)" not in text
    assert "color:red" not in text
    assert "Hidden" not in text
    assert "知识标题" in text
    assert "第一段内容。" in text
    assert "第二段内容" in text


def test_extract_csv_and_json():
    csv_data = "名称,城市\n青瓷,杭州\n大肥鱼,上海\n".encode()
    text_csv, fmt_csv = extract_text_from_bytes("cities.csv", csv_data)
    assert fmt_csv == "csv"
    assert "名称: 青瓷 | 城市: 杭州" in text_csv
    assert "名称: 大肥鱼 | 城市: 上海" in text_csv

    json_data = b'{"name":"\xe9\x9d\x92\xe7\x93\xb7","version":2}'
    text_json, fmt_json = extract_text_from_bytes("meta.json", json_data)
    assert fmt_json == "json"
    assert '"name": "青瓷"' in text_json

    with pytest.raises(ValueError, match="JSON"):
        extract_text_from_bytes("bad.json", b"{invalid")


def test_extract_docx_paragraphs_tables_and_guards():
    body = (
        "<w:p><w:r><w:t>第一段</w:t><w:br/><w:t>第二行</w:t></w:r></w:p>"
        "<w:tbl><w:tr>"
        "<w:tc><w:p><w:r><w:t>键</w:t></w:r></w:p></w:tc>"
        "<w:tc><w:p><w:r><w:t>值</w:t></w:r></w:p></w:tc>"
        "</w:tr></w:tbl>"
    )
    text, fmt = extract_text_from_bytes("doc.docx", _make_docx_bytes(body))
    assert fmt == "docx"
    assert "第一段\n第二行" in text
    assert text.count("键 | 值") == 1

    # 损坏 DOCX
    with pytest.raises(ValueError, match="DOCX"):
        extract_text_from_bytes("broken.docx", b"not-a-zip")

    # ZIP 炸弹防护（声明超大 document.xml）
    huge_xml = b"x" * (MAX_DOCX_XML_BYTES + 10)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("word/document.xml", huge_xml)
    with pytest.raises(ValueError, match="过大"):
        extract_text_from_bytes("bomb.docx", buf.getvalue())


def test_extract_pdf_and_missing_pypdf_fallback(monkeypatch):
    assert is_pdf_available() is True
    pdf_bytes = _make_minimal_pdf_bytes("Hello Qingci RAG PDF")
    text, fmt = extract_text_from_bytes("sample.pdf", pdf_bytes)
    assert fmt == "pdf"
    assert "Hello Qingci RAG PDF" in text

    real_import = builtins.__import__

    def _block_pypdf(name, globals=None, locals=None, fromlist=(), level=0):
        if name == "pypdf":
            raise ModuleNotFoundError("No module named 'pypdf'", name="pypdf")
        return real_import(name, globals, locals, fromlist, level)

    monkeypatch.setattr(builtins, "__import__", _block_pypdf)
    assert is_pdf_available() is False
    with pytest.raises(ValueError, match="pypdf"):
        extract_text_from_bytes("sample.pdf", pdf_bytes)


def test_extract_rejects_empty_oversize_and_unsupported():
    with pytest.raises(ValueError, match="不能为空"):
        extract_text_from_bytes("empty.txt", b"")
    with pytest.raises(ValueError, match="超过上限"):
        extract_text_from_bytes("big.txt", b"a" * 20, max_bytes=10)
    with pytest.raises(ValueError, match="不支持"):
        extract_text_from_bytes("app.bin", b"1234")
    with pytest.raises(ValueError, match="有效文本"):
        extract_text_from_bytes("blank.txt", b"   \n\t  ")
