# Copyright (C) 2026 Zhou Zhe (aka luoqingci)
# SPDX-License-Identifier: GPL-3.0-or-later
# Additional terms under GPLv3 Section 7: see NOTICE

"""知识库多格式文档文本提取器

支持格式：
- 纯文本 / Markdown（.txt, .md, .markdown）：UTF-8-SIG / UTF-8 / GB18030 自动探测解码
- Word（.docx）：纯标准库 zipfile + XML 提取段落与表格，含 ZIP 炸弹体积上限防护
- PDF（.pdf）：经 pypdf 逐页提取文本（纯 Python，缺依赖时抛出清晰提示）
- HTML（.html, .htm）：跳过 script/style/noscript/head，保留块级换行
- CSV（.csv）：有表头（且列数 <= 20）时格式化为「列名: 值」
- JSON（.json）：解析后 pretty-print 保留中文
"""

from __future__ import annotations

import csv
import io
import json
import re
import zipfile
from html.parser import HTMLParser
from pathlib import Path
from xml.etree import ElementTree as ET

MAX_UPLOAD_BYTES = 10 * 1024 * 1024  # 10MB
MAX_EXTRACTED_CHARS = 500_000
MAX_DOCX_XML_BYTES = 20 * 1024 * 1024  # 防 ZIP 炸弹：限制解压后的 document.xml 体积

SUPPORTED_UPLOAD_SUFFIXES: tuple[str, ...] = (
    ".txt",
    ".md",
    ".markdown",
    ".docx",
    ".pdf",
    ".html",
    ".htm",
    ".csv",
    ".json",
)

_DOC_NAME_INVALID_RE = re.compile(r"[^A-Za-z0-9_\-\u4e00-\u9fff]+")
_MULTI_BLANK_LINE_RE = re.compile(r"\n{3,}")
_HTML_SKIP_TAGS = frozenset({"script", "style", "noscript", "head"})
_HTML_BLOCK_TAGS = frozenset(
    {
        "address",
        "article",
        "aside",
        "blockquote",
        "br",
        "dd",
        "div",
        "dl",
        "dt",
        "figcaption",
        "figure",
        "footer",
        "form",
        "h1",
        "h2",
        "h3",
        "h4",
        "h5",
        "h6",
        "header",
        "hr",
        "li",
        "main",
        "nav",
        "ol",
        "p",
        "pre",
        "section",
        "table",
        "tbody",
        "td",
        "tfoot",
        "th",
        "thead",
        "tr",
        "ul",
    }
)
_WORD_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"


def _wtag(local: str) -> str:
    return f"{{{_WORD_NS}}}{local}"


def is_pdf_available() -> bool:
    """探测 pypdf 是否可用"""
    try:
        import pypdf  # noqa: F401

        return True
    except ModuleNotFoundError:
        return False


def is_supported_upload(filename: str) -> bool:
    """判断文件名扩展名是否在支持上传的格式列表中"""
    suffix = Path(filename or "").suffix.lower()
    return suffix in SUPPORTED_UPLOAD_SUFFIXES


def sanitize_doc_name(raw_name: str, fallback: str = "document") -> str:
    """将原始文件名/文档名清洗为合法知识库文档名（不含扩展名，最长 64 字符）"""
    base = Path((raw_name or "").replace("\\", "/")).name
    stem = Path(base).stem if Path(base).suffix.lower() in SUPPORTED_UPLOAD_SUFFIXES else base
    # 若本身仍带有其他扩展名，仅在 stem 非空时取 stem；这里对上传文件名也兜底去点
    cleaned = _DOC_NAME_INVALID_RE.sub("_", stem.strip())
    cleaned = re.sub(r"_+", "_", cleaned).strip("_-")
    if len(cleaned) > 64:
        cleaned = cleaned[:64].rstrip("_-")
    return cleaned or fallback


def _decode_text(data: bytes) -> str:
    """按 utf-8-sig -> utf-8 -> gb18030 -> utf-8(replace) 探测解码"""
    for encoding in ("utf-8-sig", "utf-8", "gb18030"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


def _extract_docx_paragraph(elem: ET.Element) -> str:
    parts: list[str] = []
    t_tag = _wtag("t")
    br_tag = _wtag("br")
    cr_tag = _wtag("cr")
    tab_tag = _wtag("tab")
    for node in elem.iter():
        if node.tag == t_tag and node.text:
            parts.append(node.text)
        elif node.tag in (br_tag, cr_tag):
            parts.append("\n")
        elif node.tag == tab_tag:
            parts.append("\t")
    return "".join(parts).strip()


def _extract_docx(data: bytes) -> str:
    """提取 DOCX 正文段落与表格行（避免段落与表格重复输出）"""
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            try:
                info = zf.getinfo("word/document.xml")
            except KeyError as exc:
                raise ValueError("DOCX 文件损坏或格式无效：缺少 word/document.xml") from exc
            if info.file_size > MAX_DOCX_XML_BYTES:
                raise ValueError(
                    f"DOCX 解压后正文过大（超过 {MAX_DOCX_XML_BYTES // (1024 * 1024)}MB 限制）"
                )
            with zf.open(info, "r") as fh:
                xml_bytes = fh.read(MAX_DOCX_XML_BYTES + 1)
            if len(xml_bytes) > MAX_DOCX_XML_BYTES:
                raise ValueError(
                    f"DOCX 解压后正文过大（超过 {MAX_DOCX_XML_BYTES // (1024 * 1024)}MB 限制）"
                )
    except ValueError:
        raise
    except (zipfile.BadZipFile, OSError, RuntimeError) as exc:
        raise ValueError("DOCX 文件损坏或格式无效") from exc

    try:
        root = ET.fromstring(xml_bytes)
    except ET.ParseError as exc:
        raise ValueError("DOCX 文件损坏或格式无效") from exc

    body = root.find(_wtag("body"))
    container = body if body is not None else root
    p_tag = _wtag("p")
    tbl_tag = _wtag("tbl")
    tr_tag = _wtag("tr")
    tc_tag = _wtag("tc")

    lines: list[str] = []
    for child in container:
        if child.tag == p_tag:
            text = _extract_docx_paragraph(child)
            if text:
                lines.append(text)
        elif child.tag == tbl_tag:
            for row in child.findall(tr_tag):
                cells: list[str] = []
                for cell in row.findall(tc_tag):
                    cell_parts = [
                        txt for p in cell.findall(p_tag) if (txt := _extract_docx_paragraph(p))
                    ]
                    cells.append(" ".join(cell_parts).strip())
                if any(cells):
                    lines.append(" | ".join(cells))
    return "\n".join(lines)


class _TextHTMLParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._skip_depth = 0
        self._parts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        low = tag.lower()
        if low in _HTML_SKIP_TAGS:
            self._skip_depth += 1
            return
        if self._skip_depth == 0 and low in _HTML_BLOCK_TAGS:
            self._parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        low = tag.lower()
        if low in _HTML_SKIP_TAGS:
            if self._skip_depth > 0:
                self._skip_depth -= 1
            return
        if self._skip_depth == 0 and low in _HTML_BLOCK_TAGS:
            self._parts.append("\n")

    def handle_data(self, data: str) -> None:
        if self._skip_depth == 0 and data:
            self._parts.append(data)

    def get_text(self) -> str:
        raw = "".join(self._parts).replace("\r\n", "\n").replace("\r", "\n")
        cleaned_lines = [line.strip() for line in raw.split("\n")]
        joined = "\n".join(cleaned_lines)
        return _MULTI_BLANK_LINE_RE.sub("\n\n", joined).strip()


def _extract_html(data: bytes) -> str:
    html = _decode_text(data)
    parser = _TextHTMLParser()
    parser.feed(html)
    parser.close()
    return parser.get_text()


def _extract_csv(data: bytes) -> str:
    raw = _decode_text(data)
    rows = [row for row in csv.reader(io.StringIO(raw)) if any(cell.strip() for cell in row)]
    if not rows:
        return ""
    header = [cell.strip() for cell in rows[0]]
    use_header = len(rows) >= 2 and 1 <= len(header) <= 20 and all(header)
    lines: list[str] = []
    if use_header:
        for row in rows[1:]:
            pairs = [
                f"{header[i]}: {row[i].strip()}"
                for i in range(min(len(header), len(row)))
                if row[i].strip()
            ]
            if pairs:
                lines.append(" | ".join(pairs))
    else:
        for row in rows:
            line = " | ".join(cell.strip() for cell in row if cell.strip())
            if line:
                lines.append(line)
    return "\n".join(lines)


def _extract_json(data: bytes) -> str:
    raw = _decode_text(data)
    try:
        obj = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ValueError(f"JSON 文件格式无效：{exc.msg}") from exc
    return json.dumps(obj, ensure_ascii=False, indent=2)


def _extract_pdf(data: bytes) -> str:
    try:
        import pypdf
    except ModuleNotFoundError as exc:
        raise ValueError("PDF 解析需要安装 pypdf 依赖") from exc

    try:
        reader = pypdf.PdfReader(io.BytesIO(data))
        if reader.is_encrypted:
            try:
                decrypted = reader.decrypt("")
            except Exception as exc:
                raise ValueError("PDF 文件已加密，无法提取文本") from exc
            if not decrypted:
                raise ValueError("PDF 文件已加密，无法提取文本")
        pages: list[str] = []
        for page in reader.pages:
            page_text = (page.extract_text() or "").strip()
            if page_text:
                pages.append(page_text)
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError(f"PDF 文件损坏或无法解析：{exc}") from exc
    return "\n\n".join(pages)


def extract_text_from_bytes(
    filename: str,
    data: bytes,
    *,
    max_bytes: int = MAX_UPLOAD_BYTES,
) -> tuple[str, str]:
    """从上传文件字节流中提取纯文本，返回 ``(text, format_label)``

    Raises:
        ValueError: 文件为空、超出体积上限、格式不支持、文件损坏或未提取到文本。
    """
    if not data:
        raise ValueError("文件内容不能为空")
    if len(data) > max_bytes:
        limit_mb = max_bytes / (1024 * 1024)
        raise ValueError(f"文件大小超过上限（最大 {limit_mb:g}MB）")

    suffix = Path(filename or "").suffix.lower()
    if suffix not in SUPPORTED_UPLOAD_SUFFIXES:
        supported = ", ".join(SUPPORTED_UPLOAD_SUFFIXES)
        raise ValueError(f"不支持的文件格式：{suffix or '（无扩展名）'}（支持 {supported}）")

    if suffix in (".md", ".markdown"):
        text, fmt = _decode_text(data), "markdown"
    elif suffix == ".txt":
        text, fmt = _decode_text(data), "text"
    elif suffix == ".docx":
        text, fmt = _extract_docx(data), "docx"
    elif suffix == ".pdf":
        text, fmt = _extract_pdf(data), "pdf"
    elif suffix in (".html", ".htm"):
        text, fmt = _extract_html(data), "html"
    elif suffix == ".csv":
        text, fmt = _extract_csv(data), "csv"
    elif suffix == ".json":
        text, fmt = _extract_json(data), "json"
    else:
        raise ValueError(f"不支持的文件格式：{suffix}")

    text = text.replace("\r\n", "\n").replace("\r", "\n").strip()
    if not text:
        raise ValueError("未能从文件中提取到有效文本内容")
    if len(text) > MAX_EXTRACTED_CHARS:
        text = text[:MAX_EXTRACTED_CHARS].rstrip()
    return text, fmt
