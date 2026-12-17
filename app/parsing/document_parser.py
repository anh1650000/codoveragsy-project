"""Đọc PDF có lớp chữ và DOCX thành các chunk văn bản có cấu trúc bảng và vị trí nguồn."""

from __future__ import annotations

import math
import re
from collections import Counter
from pathlib import Path

import pdfplumber
from docx import Document
from docx.oxml.table import CT_Tbl
from docx.oxml.text.paragraph import CT_P
from docx.table import Table
from docx.text.paragraph import Paragraph

_HEADING_PREFIX_RE = re.compile(
    r"^(?:điều\s+\d+|chương\s+[ivxlcdm0-9]+|phần\s+[ivxlcdm0-9]+|phụ\s+lục\s+[a-z0-9]+|mục\s+\d+)\b",
    re.IGNORECASE,
)
_PAGE_NUMBER_LINE_RE = re.compile(
    r"^(?:trang|page)\s+#(?:\s*(?:/|of|trên)\s*#)?$|^#(?:\s*/\s*#)?$"
)


def _is_heading_text(text: str, style_name: str | None = None) -> bool:
    """Phân loại đoạn tiêu đề dựa trên style DOCX hoặc mẫu tiêu đề hợp đồng tiếng Việt."""
    if style_name and style_name.strip().lower().startswith("heading"):
        return True
    cleaned = text.strip()
    if not cleaned or len(cleaned) > 120:
        return False
    if _HEADING_PREFIX_RE.match(cleaned):
        return True
    letters = [ch for ch in cleaned if ch.isalpha()]
    return len(letters) >= 4 and all(ch.isupper() for ch in letters)


def _normalize_header_footer_sig(text: str) -> str:
    """Chuẩn hóa dòng đầu/cuối trang bằng cách thay số thành '#' để nhận diện header/footer lặp."""
    lowered = " ".join(text.strip().lower().split())
    return re.sub(r"\d+", "#", lowered)


def parse_document(file_path: str | Path) -> list[dict[str, int | None | str]]:
    """Trả về các chunk theo thứ tự tài liệu, mỗi chunk có chunk_id, page, text và block_type."""
    path = Path(file_path)
    if not path.is_file():
        raise FileNotFoundError(path)

    suffix = path.suffix.lower()
    if suffix == ".pdf":
        return _parse_pdf(path)
    if suffix == ".docx":
        return _parse_docx(path)
    raise ValueError(f"Định dạng tài liệu không được hỗ trợ: {suffix or '(không có)'}")


def _extract_pdf_page_items(page: pdfplumber.page.Page) -> list[tuple[float, str, str]]:
    """Trích các dòng văn bản và hàng bảng trên một trang PDF theo thứ tự từ trên xuống dưới."""
    items: list[tuple[float, str, str]] = []
    table_bboxes: list[tuple[float, float, float, float]] = []

    found_tables = page.find_tables() or []
    for table in found_tables:
        rows_data = table.extract(x_tolerance=2.0) or []
        valid_rows: list[list[str]] = []
        for row in rows_data:
            cells = [" ".join(str(cell or "").split()) for cell in row]
            non_empty = [c for c in cells if c]
            if non_empty:
                valid_rows.append(non_empty)

        # Chỉ coi là bảng hợp lệ khi có >= 2 hàng hoặc >= 2 cột để tránh cắt nhầm khung viền đoạn văn.
        has_multi_col = any(len(r) >= 2 for r in valid_rows)
        if len(valid_rows) >= 2 or has_multi_col:
            table_bboxes.append(tuple(float(v) for v in table.bbox))
            table_rows = getattr(table, "rows", None) or []
            row_idx = 0
            for raw_row in rows_data:
                cells = [" ".join(str(cell or "").split()) for cell in raw_row]
                non_empty = [c for c in cells if c]
                if non_empty:
                    if row_idx < len(table_rows) and getattr(table_rows[row_idx], "bbox", None):
                        top_y = float(table_rows[row_idx].bbox[1])
                    else:
                        top_y = float(table.bbox[1]) + row_idx * 12.0
                    items.append((top_y, " | ".join(non_empty), "table_row"))
                row_idx += 1

    if table_bboxes:
        def _not_inside_tables(obj: dict) -> bool:
            if not all(k in obj for k in ("x0", "top", "x1", "bottom")):
                return True
            cx = (float(obj["x0"]) + float(obj["x1"])) / 2.0
            cy = (float(obj["top"]) + float(obj["bottom"])) / 2.0
            return not any(
                x0 - 1.0 <= cx <= x1 + 1.0 and top - 1.0 <= cy <= bottom + 1.0
                for x0, top, x1, bottom in table_bboxes
            )

        text_page = page.filter(_not_inside_tables)
    else:
        text_page = page

    lines = text_page.extract_text_lines(x_tolerance=2.0, return_chars=False) or []
    if lines:
        for line in lines:
            text = str(line.get("text") or "").strip()
            if text:
                top_y = float(line.get("top") or 0.0)
                block_type = "heading" if _is_heading_text(text) else "paragraph"
                items.append((top_y, text, block_type))
    else:
        # Dự phòng nếu extract_text_lines trả rỗng trên một số PDF đặc biệt.
        fallback_text = text_page.extract_text(x_tolerance=2.0) or ""
        for idx, raw_line in enumerate(fallback_text.splitlines()):
            text = raw_line.strip()
            if text:
                block_type = "heading" if _is_heading_text(text) else "paragraph"
                items.append((float(idx * 12), text, block_type))

    items.sort(key=lambda item: item[0])
    return items


def _strip_repeated_headers_footers(
    pages_items: list[tuple[int, list[tuple[float, str, str]]]],
) -> list[tuple[int, list[tuple[float, str, str]]]]:
    """Lọc bỏ header/footer lặp lại ở đầu/cuối nhiều trang trên PDF nhiều trang."""
    total_pages = len(pages_items)
    if total_pages < 3:
        return pages_items

    sig_page_counts: Counter[str] = Counter()
    for _page_num, page_items in pages_items:
        non_table_indices = [idx for idx, it in enumerate(page_items) if it[2] != "table_row"]
        if len(non_table_indices) < 3:
            continue
        edge_indices = {non_table_indices[0], non_table_indices[-1]}
        page_sigs = {_normalize_header_footer_sig(page_items[idx][1]) for idx in edge_indices}
        for sig in page_sigs:
            if sig:
                sig_page_counts[sig] += 1

    min_repeat = max(3, math.ceil(0.6 * total_pages))
    repeated_sigs = {
        sig
        for sig, count in sig_page_counts.items()
        if count >= min_repeat or _PAGE_NUMBER_LINE_RE.match(sig)
    }
    if not repeated_sigs:
        return pages_items

    cleaned_pages: list[tuple[int, list[tuple[float, str, str]]]] = []
    for page_num, page_items in pages_items:
        non_table_indices = [idx for idx, it in enumerate(page_items) if it[2] != "table_row"]
        edge_indices = (
            {non_table_indices[0], non_table_indices[-1]}
            if len(non_table_indices) >= 3
            else set()
        )
        kept: list[tuple[float, str, str]] = []
        for idx, item in enumerate(page_items):
            if idx in edge_indices and _normalize_header_footer_sig(item[1]) in repeated_sigs:
                continue
            kept.append(item)
        cleaned_pages.append((page_num, kept))
    return cleaned_pages


def _parse_pdf(path: Path) -> list[dict[str, int | None | str]]:
    pages_items: list[tuple[int, list[tuple[float, str, str]]]] = []
    with pdfplumber.open(path) as pdf:
        for page_number, page in enumerate(pdf.pages, start=1):
            page_items = _extract_pdf_page_items(page)
            if page_items:
                pages_items.append((page_number, page_items))

    pages_items = _strip_repeated_headers_footers(pages_items)

    chunks: list[dict[str, int | None | str]] = []
    for page_number, page_items in pages_items:
        for _top_y, text, block_type in page_items:
            chunks.append(
                {
                    "chunk_id": len(chunks),
                    "page": page_number,
                    "text": text,
                    "block_type": block_type,
                }
            )
    if not chunks:
        raise ValueError(f"PDF không có lớp văn bản đọc được: {path.name}")
    return chunks


def _parse_docx(path: Path) -> list[dict[str, int | None | str]]:
    chunks: list[dict[str, int | None | str]] = []
    document = Document(path)
    # Duyệt trực tiếp document.element.body để giữ đúng thứ tự xen kẽ giữa đoạn văn và bảng biểu
    # (khắc phục lỗi V1 bỏ qua hoàn toàn document.tables trong các hợp đồng thực tế).
    for child in document.element.body:
        if isinstance(child, CT_P):
            paragraph = Paragraph(child, document)
            text = paragraph.text.strip()
            if text:
                style_name = paragraph.style.name if paragraph.style else None
                block_type = "heading" if _is_heading_text(text, style_name) else "paragraph"
                chunks.append(
                    {
                        "chunk_id": len(chunks),
                        "page": None,
                        "text": text,
                        "block_type": block_type,
                    }
                )
        elif isinstance(child, CT_Tbl):
            table = Table(child, document)
            for row in table.rows:
                # Khử trùng các ô merge ngang có cùng phần tử XML _tc.
                seen_tcs: set[int] = set()
                cells_text: list[str] = []
                for cell in row.cells:
                    tc_id = id(cell._tc)
                    if tc_id in seen_tcs:
                        continue
                    seen_tcs.add(tc_id)
                    cleaned_cell = " ".join(cell.text.split())
                    if cleaned_cell:
                        cells_text.append(cleaned_cell)
                if cells_text:
                    chunks.append(
                        {
                            "chunk_id": len(chunks),
                            "page": None,
                            "text": " | ".join(cells_text),
                            "block_type": "table_row",
                        }
                    )
    if not chunks:
        raise ValueError(f"DOCX không có đoạn văn bản đọc được: {path.name}")
    return chunks
